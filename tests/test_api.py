"""Exercise the prototype HTTP API on loopback with an isolated database."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import server


class RelayTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        http = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.addCleanup(http.server_close)
        self.url = f"http://127.0.0.1:{http.server_port}/"
        settings = patch.multiple(server, create=True, DB=str(Path(temp.name) / "test.sqlite"),
                                  PUBLIC=self.url, KEY="local-test-only")
        settings.start()
        self.addCleanup(settings.stop)
        server.setup()
        threading.Thread(target=http.serve_forever, daemon=True).start()
        self.addCleanup(http.shutdown)

    def post(self, op, host=False, **fields):
        payload = json.dumps(dict(op=op, visitor="test", **fields)).encode()
        headers = {"Content-Type": "application/json"}
        if host:
            headers["Authorization"] = "Bearer " + server.KEY
        with urlopen(Request(self.url + "api", payload, headers), timeout=5) as response:
            return json.load(response)

    def test_categories_and_topics(self):
        self.post("ask", body="Where can I download the slides?", mode="Virtual")
        self.post("ask", body="Are the slides available?", mode="In person")
        self.post("ask", body="I cannot hear the audio", mode="Virtual")
        data = self.post("read", host=True)
        self.assertIn(["slides", 2], data["topics"])
        self.assertEqual([q["cat"] for q in data["rows"]],
                         ["Technical help", "Resources", "Resources"])

    def test_vote_and_moderation(self):
        self.post("ask", body="When is lunch?", mode="Virtual")
        with self.assertRaises(HTTPError) as denied:
            self.post("edit", id=1, hidden=True)
        self.assertEqual(denied.exception.code, 400)
        for _ in range(2):
            self.post("vote", id=1, on=True)
        self.post("edit", host=True, id=1, done=True, answer="Noon", cat="General")
        question = self.post("read")["rows"][0]
        self.assertEqual(question["votes"], 1)
        self.assertEqual(question["answer"], "Noon")
        self.assertEqual(question["cat"], "General")
        self.post("edit", host=True, id=1, hidden=True)
        self.assertFalse(self.post("read")["rows"])
        self.assertEqual(len(self.post("read", host=True)["rows"]), 1)

    def test_pause(self):
        self.post("settings", host=True, title="Conference", paused=True)
        with self.assertRaises(HTTPError) as paused:
            self.post("ask", body="Hi", mode="Virtual")
        self.assertEqual(paused.exception.code, 400)

    def test_qr(self):
        with urlopen(self.url + "qr", timeout=5) as response:
            self.assertIn(b"<svg", response.read())
