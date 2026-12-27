"""Run actual SDK serialization and parsing against a local mock transport."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from openai import OpenAI

import intelligence as ai
import server
from provider import Provider


class WorkerTest(unittest.TestCase):
    client_address = ("unit", 0)
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        config = patch.multiple(server, DB=str(Path(temp.name)/"db"), AI=True,
                                PUBLIC="http://localhost/", create=True)
        config.start()
        self.addCleanup(config.stop)
        server.setup()
        self.db = sqlite3.connect(server.DB)
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        client = OpenAI(api_key="unit-test", max_retries=0, base_url="https://mock.invalid/v1",
                        http_client=httpx.Client(transport=httpx.MockTransport(self.respond)))
        self.addCleanup(client.close)
        self.provider = Provider(client)
        self.calls = []
        self.sources = [1,2]
        self.category = "Resources"
        self.error = False

    def respond(self, request):
        data = json.loads(request.content)
        self.calls.append(data)
        if self.error:
            return httpx.Response(503, json={"error":{"message":"test failure"}})
        if request.url.path.endswith("embeddings"):
            return httpx.Response(200,json={"data":[{"index":0,"object":"embedding",
                                  "embedding":[1.0]+[0.0]*511}]})
        name = data["text"]["format"]["name"]
        result = {
            "Category": dict(category=self.category, uncertain=False),
            "Matches": dict(duplicates=[1]),
            "Analysis": dict(findings=[dict(theme="Materials", summary="Slides requested",
                                            sources=self.sources,sentiment="neutral")])
        }[name]
        return httpx.Response(200,json={
            "id":"resp_1","object":"response","created_at":1,"status":"completed",
            "model":data["model"],"output":[{"id":"msg_1","type":"message",
            "role":"assistant","status":"completed","content":[{"type":"output_text",
            "annotations":[],"text":json.dumps(result)}]}]})

    def api(self, op, host=True, **kwargs):
        with self.db:
            return server.Handler.api(self,self.db,dict(op=op,visitor="private-visitor",**kwargs),host)

    def ask(self, text):
        self.api("ask",host=False,body=text,mode="Virtual",name="Private Name",aiNotice=True)

    def drain(self):
        for _ in range(20):
            with self.db:
                self.db.execute("UPDATE jobs SET due=0 WHERE tries<3 AND kind!='summary'")
                self.db.execute("UPDATE jobs SET due=1 WHERE tries<3 AND kind='summary'")
            if not ai.step(self.db,self.provider,server.CATS):
                return
        self.fail("Worker failed to drain")

    def test_semantic_workflow(self):
        self.ask("Can I get the materials at alice@example.com?")
        self.ask("Could you send the deck?")
        self.drain()
        data=self.api("read")
        self.assertEqual(data["failed"],0)
        self.assertEqual(data["findings"][0]["sources"],[1,2])
        self.assertEqual(data["pairs"],[dict(a=1,b=2,reason="AI similarity")])
        self.assertTrue(all(r["source"]=="AI" and r["cat"]=="Resources" for r in data["rows"]))
        payload=json.dumps(self.calls)
        for secret in ("alice@example.com","Private Name","private-visitor"):
            self.assertNotIn(secret,payload)
        self.assertTrue(all(d.get("store") is False for d in self.calls if "text" in d))
        self.assertNotIn("pairs",self.api("read",host=False))
        with self.assertRaises(ValueError):
            self.api("review",host=False,id=1,other=2,action="confirm")
        self.api("review",id=1,other=2,action="confirm")
        self.assertEqual([r["cluster"] for r in self.api("read")["rows"]],[1,1])
        self.api("review",id=1,action="split")
        self.assertEqual([r["cluster"] for r in self.api("read")["rows"]],[None,None])
        self.assertFalse(self.api("read")["pairs"])

    def test_manual_override_and_hidden_evidence(self):
        self.ask("A question")
        self.ask("Another question")
        self.api("edit",id=1,cat="Schedule")
        self.drain()
        self.assertEqual(self.api("read")["rows"][-1]["cat"],"Schedule")
        self.api("edit",id=1,hidden=True)
        self.assertFalse(self.api("read")["findings"])
        self.drain()
        self.assertFalse(self.api("read")["findings"])
        self.assertFalse(self.api("read")["pairs"])
        self.assertEqual(self.api("read")["failed"],1)
        self.sources=[2]
        self.api("retry")
        self.drain()
        self.assertEqual(self.api("read")["findings"][0]["sources"],[2])

    def test_failure_and_recovery(self):
        self.error=True
        self.ask("Where is the venue?")
        self.drain()
        self.assertEqual(self.api("read")["failed"],3)
        self.assertEqual(self.api("read")["rows"][0]["cat"],"Venue & travel")
        self.error=False
        self.sources=[1]
        self.api("retry")
        self.drain()
        self.assertEqual(self.api("read")["failed"],0)
        self.assertEqual(self.api("read")["rows"][0]["source"],"AI")

    def test_local_only_and_rejection(self):
        with patch.object(server,"AI",None):
            self.ask("Where is lunch?")
            self.ask("WHERE  is lunch?")
            self.assertEqual(len(self.api("read")["pairs"]),1)
            self.api("review",id=1,other=2,action="reject")
            self.assertFalse(self.api("read")["pairs"])
        self.drain()
        self.assertFalse(self.calls)

    def test_invalid_category(self):
        self.category="Not a category"
        self.sources=[1]
        self.ask("Slides?")
        self.drain()
        self.assertEqual(self.api("read")["rows"][0]["cat"],"Resources")
        self.assertEqual(self.api("read")["failed"],1)

    def test_stale_summary_after_hide(self):
        self.ask("First")
        self.ask("Second")
        original=self.provider.summarize
        def during_request(rows):
            self.api("edit",id=1,hidden=True)
            return original(rows)
        with patch.object(self.provider,"summarize",during_request):
            with self.db:
                self.db.execute("UPDATE jobs SET due=0 WHERE kind='summary'")
            ai.step(self.db,self.provider,server.CATS)
        self.assertFalse(self.api("read")["findings"])

    def test_no_processing_without_notice(self):
        with self.assertRaises(ValueError):
            self.api("ask",host=False,body="test",mode="Virtual")
        self.assertFalse(self.api("read")["rows"])

    def test_group_answer_and_summary_review(self):
        self.ask("Where are the slides?")
        self.ask("Could you send the deck?")
        self.drain()
        initial=self.api("read")
        self.api("edit_finding",index=0,version=initial["version"],theme="Materials",summary="Slides requested by attendees")
        edited=self.api("read")
        self.assertTrue(edited["findings"][0]["reviewed"])
        with self.assertRaises(ValueError):
            self.api("edit_finding",index=0,version=initial["version"],theme="Old",summary="Outdated")
        self.api("review",id=1,other=2,action="confirm")
        self.api("group_answer",cluster=1,ids=[2],answer="Tomorrow")
        rows={r["id"]:r for r in self.api("read")["rows"]}
        self.assertTrue(rows[2]["done"])
        self.assertFalse(rows[1]["done"])
        with self.assertRaises(ValueError):
            self.api("group_answer",host=False,cluster=1,ids=[1],answer="No")
