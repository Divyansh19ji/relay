"""Integration tests require a disposable PostgreSQL database with pgvector."""

import os
import time
import unittest
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

DSN = os.getenv("TEST_DATABASE_URL")
SITE = "https://relay.example"
IDP = "https://accounts.example"
HEADERS = {"Origin": SITE, "X-Relay": "1"}


@unittest.skipUnless(DSN, "Set TEST_DATABASE_URL for PostgreSQL tests")
class HostedTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        from fastapi.testclient import TestClient
        from joserfc.jwk import RSAKey

        import storage
        from hosted import create_app

        cls.key = RSAKey.generate_key(2048, parameters={"kid": "unit"})
        cls.conn = psycopg.connect(DSN, autocommit=True, prepare_threshold=None)
        cls.addClassCleanup(cls.conn.close)
        if cls.conn.execute("SELECT to_regclass('public.settings')").fetchone()[0]:
            raise RuntimeError("Use a new empty test database")
        storage.migrate(cls.conn)
        storage.migrate(cls.conn)
        with patch.dict(
            os.environ,
            DATABASE_URL=DSN,
            RELAY_URL=SITE,
            OIDC_ISSUER=IDP,
            OIDC_CLIENT_ID="relay",
            OIDC_CLIENT_SECRET="dummy",
            SESSION_SECRET="S" * 48,
            STAFF_ROLES='{"alice":"organizer","bob":"moderator"}',
            RELAY_AI="1",
            EMBED_ORIGINS="",
        ):
            cls.app = create_app()
        cls.auth = cls.app.state.oidc
        metadata = {
            "issuer": IDP,
            "authorization_endpoint": IDP + "/authorize",
            "token_endpoint": IDP + "/token",
            "jwks": {"keys": [cls.key.as_dict(private=False)]},
            "id_token_signing_alg_values_supported": ["RS256"],
        }
        cls.auth.server_metadata.update(metadata)
        cls.auth.load_server_metadata = AsyncMock(return_value=metadata)
        cls.client = TestClient(cls.app, base_url=SITE, follow_redirects=False)
        cls.client.__enter__()
        cls.addClassCleanup(cls.client.__exit__, None, None, None)

    def setUp(self):
        self.client.cookies.clear()
        self.conn.execute(
            "TRUNCATE questions,votes,pairs,enrichment,jobs,audit,staff_sessions,requests,buckets RESTART IDENTITY"
        )
        self.conn.execute("UPDATE runtime SET expired=false,calls=0")
        self.conn.execute("UPDATE settings SET paused=0")
        self.conn.execute("UPDATE report SET findings='[]'")

    def login(self, user, expected=303):
        from joserfc import jwt

        r = self.client.get("/login")
        params = parse_qs(urlsplit(r.headers["location"]).query)
        self.assertEqual(params["code_challenge_method"], ["S256"])
        now = int(time.time())
        token = jwt.encode(
            {"alg": "RS256", "kid": "unit"},
            {
                "iss": IDP,
                "aud": "relay",
                "iat": now,
                "sub": user,
                "exp": now + 600,
                "nonce": params["nonce"][0],
            },
            self.key,
        )
        with patch.object(
            self.auth, "fetch_access_token", AsyncMock(return_value={"id_token": token})
        ):
            response = self.client.get(
                "/auth/callback", params={"state": params["state"][0], "code": "test"}
            )
            self.assertEqual(response.status_code, expected, response.text)
        if expected == 303:
            self.assertIn("HttpOnly", response.headers["set-cookie"])
            self.assertIn("Secure", response.headers["set-cookie"])

    def post(self, op, staff=False, expected=200, **data):
        r = self.client.post(
            "/staff/api" if staff else "/api",
            headers=HEADERS,
            json=dict(op=op, visitor="abc", **data),
        )
        self.assertEqual(r.status_code, expected, r.text)
        return r.json()

    def test_login_and_roles(self):
        self.assertEqual(self.client.get("/readyz").status_code, 200)
        self.assertEqual(self.client.get("/host").status_code, 303)
        self.assertEqual(
            self.client.get("/auth/callback?state=bad&code=test").status_code, 401
        )
        self.assertTrue(
            self.client.get("/embed")
            .headers["content-security-policy"]
            .endswith("frame-ancestors 'self'")
        )
        self.post("read", True, 401)
        self.login("unknown", 403)
        self.login("bob")
        self.assertEqual(self.client.get("/host").status_code, 200)
        self.assertEqual(self.post("read", True)["role"], "moderator")
        self.post("settings", True, 403, title="Blocked")
        self.post("settings", False, 403, title="Blocked")
        self.assertFalse(self.post("read")["host"])
        self.assertEqual(
            self.client.post("/staff/api", json={"op": "read"}).status_code, 403
        )
        old = self.client.cookies.get("__Host-relay")
        self.assertEqual(self.client.post("/logout", headers=HEADERS).status_code, 200)
        self.client.cookies.set("__Host-relay", old)
        self.post("read", True, 401)

    def test_organizer_flow(self):
        self.login("alice")
        for i in ("a", "a", "b"):
            self.post(
                "ask", body="When is lunch?", mode="Virtual", aiNotice=True, requestId=i
            )
        self.post("vote", id=1, on=True)
        self.post("vote", id=1, on=True)
        r = self.post("read", True)
        self.assertEqual(len(r["rows"]), 2)
        self.assertEqual(r["rows"][-1]["votes"], 1)
        self.assertEqual(len(r["pairs"]), 1)
        self.post("review", True, id=1, other=2, action="confirm")
        self.assertEqual(self.post("read", True)["rows"][0]["cluster"], 1)
        self.post("review", True, id=1, action="split")
        self.post("edit", True, id=1, hidden=True)
        self.assertEqual(len(self.post("read")["rows"]), 1)
        self.post("settings", True, title="Event", paused=True)
        self.post("ask", expected=400, body="Blocked", mode="Virtual", aiNotice=True)
        self.assertEqual(
            self.conn.execute("SELECT count(*) FROM audit").fetchone()[0], 4
        )

    def test_worker_and_retention(self):
        from test_ai import WorkerTest

        import intelligence
        import server
        import storage
        import worker

        mock = WorkerTest()
        mock.setUp()
        self.addCleanup(mock.doCleanups)
        for text in ["Get slides?", "Share the deck?"]:
            self.post("ask", body=text, mode="Virtual", aiNotice=True)
        for _ in range(10):
            self.conn.execute(
                "UPDATE jobs SET due=CASE WHEN kind='summary' THEN 1 ELSE 0 END"
            )
            if not intelligence.step(
                storage.Postgres(self.conn), mock.provider, server.CATS
            ):
                break
        self.assertEqual(
            self.conn.execute("SELECT count(*) FROM jobs").fetchone()[0], 0
        )
        self.assertEqual(
            self.conn.execute("SELECT count(vector) FROM enrichment").fetchone()[0], 2
        )
        self.assertEqual(
            self.conn.execute("SELECT reason FROM pairs").fetchone()[0], "AI similarity"
        )
        worker.reserve(self.conn, 1)
        with self.assertRaises(RuntimeError):
            worker.reserve(self.conn, 1)
        worker.maintain(self.conn, True, datetime(2000, 1, 1, tzinfo=UTC))
        self.post("read", expected=410)
        self.assertEqual(
            self.conn.execute("SELECT count(*) FROM questions").fetchone()[0], 0
        )

    def test_event_directory_isolation(self):
        self.login("alice")
        r=self.client.post("/directory",headers=HEADERS,json={"op":"create","slug":"second","title":"Second conference"})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(len(r.json()["events"]),2)
        r=self.client.post("/e/second/api",headers=HEADERS,json={"op":"ask","visitor":"test","body":"Second question","mode":"Virtual","aiNotice":True})
        self.assertEqual(r.status_code,200,r.text)
        self.assertFalse(self.post("read")["rows"])
        data=self.client.post("/e/second/staff/api",headers=HEADERS,json={"op":"read","visitor":"test"}).json()
        self.assertEqual(data["rows"][0]["body"],"Second question")
        self.assertEqual(self.client.get("/e/second/embed").status_code,200)
        import meetings
        self.assertTrue(meetings.ingest(self.conn,"zoom","second","message-1","!relay Where is lunch?"))
        self.assertFalse(meetings.ingest(self.conn,"zoom","second","message-1","!relay Where is lunch?"))

    def test_free_demo_auth(self):
        from fastapi.testclient import TestClient
        from hosted import create_app
        with patch.dict(os.environ,DATABASE_URL=DSN,RELAY_URL=SITE,RELAY_DEMO="1",
                        SESSION_SECRET="s"*48,DEMO_ACCESS_KEY="k"*48,RELAY_AI="0"):
            app=create_app()
        with TestClient(app,base_url=SITE,follow_redirects=False) as demo:
            self.assertEqual(demo.get("/host").status_code,303)
            self.assertIn("Relay demo organizer",demo.get("/login").text)
            self.assertEqual(demo.post("/demo/login",json={"key":"k"*48}).status_code,403)
            self.assertEqual(demo.post("/demo/login",headers=HEADERS,json={"key":"wrong"}).status_code,401)
            self.assertEqual(demo.post("/demo/login",headers=HEADERS,json={"key":"k"*48}).status_code,200)
            self.assertEqual(demo.get("/dashboard").status_code,200)
            self.assertEqual(demo.post("/logout",headers=HEADERS).status_code,200)
            self.assertEqual(demo.get("/host").status_code,303)
        self.assertEqual(self.client.post("/demo/login",headers=HEADERS,json={"key":"k"*48}).status_code,404)
