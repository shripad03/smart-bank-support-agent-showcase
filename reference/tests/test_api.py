"""API checks: sign-in and session tokens, the rate limit, identity from the token only, streaming and handoff status."""
import json
import os
import time
import unittest
from unittest.mock import patch

import jwt
from fastapi.testclient import TestClient

from agent.schemas import RouteDecision
from service import app as service
from service import auth
from tests.fakes import AgentTestCase, load_queries

CODE = "test-access-code"
FEE = next(q["query"] for q in load_queries() if q["id"] == "Q02")
FRAUD = next(q["query"] for q in load_queries() if q["id"] == "Q10")


class CorsOriginsTest(unittest.TestCase):
    def test_a_pasted_address_with_a_trailing_slash_or_spaces_still_matches_the_browser_origin(self):
        self.assertEqual(service.parse_origins("https://ui.onrender.com/, https://other.example.com "),
                         ["https://ui.onrender.com", "https://other.example.com"])
        self.assertEqual(service.parse_origins(""), [])


class ApiTest(AgentTestCase):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, {"ACCESS_TOKEN": CODE, "JWT_SECRET": "unit-test-signing-secret"})
        env.start()
        self.addCleanup(env.stop)
        service._hits.clear()
        service._failed_logins.clear()
        auth.reset()
        self.client = TestClient(service.app)

    def login(self, customer="CST-1001", code=CODE):
        return self.client.post("/auth/login", json={"customer_id": customer, "access_code": code})

    def headers(self, customer="CST-1001"):
        return {"Authorization": f"Bearer {self.login(customer).json()['access_token']}"}

    def chat(self, message=FEE, customer="CST-1001", **body):
        return self.client.post("/chat", json={"message": message, **body}, headers=self.headers(customer))

    # ---- sign-in -------------------------------------------------------------------------------------------

    def test_health_and_customer_list_need_no_token(self):
        self.assertEqual(self.client.get("/health").json()["status"], "ok")
        names = self.client.get("/auth/customers").json()
        self.assertIn({"customer_id": "CST-1001", "name": "Sarah Mitchell"}, names)

    def test_login_issues_a_15_minute_token_with_subject_audience_and_demo_verification(self):
        body = self.login().json()
        claims = auth.decode_access(body["access_token"])
        self.assertEqual((claims["sub"], claims["aud"], claims["ver"]), ("CST-1001", "customer", "demo"))
        self.assertEqual(claims["exp"] - claims["iat"], 900)
        self.assertEqual((body["expires_in"], body["display_name"]), (900, "Sarah Mitchell"))

    def test_a_code_with_stray_whitespace_still_works_on_either_side(self):
        self.assertEqual(self.login(code=f"  {CODE}\n").status_code, 200)
        with patch.dict(os.environ, {"ACCESS_TOKEN": f"{CODE} \n"}):
            self.assertEqual(self.login().status_code, 200)

    def test_wrong_code_and_unknown_customer_are_rejected_and_repeated_failures_are_limited(self):
        self.assertEqual(self.login(code="wrong").status_code, 401)
        self.assertEqual(self.login(customer="CST-9999").status_code, 401)
        with patch.object(service, "LOGIN_LIMIT", 3):
            self.assertEqual(self.login(code="wrong").status_code, 401)
            limited = self.login(code="wrong")
        self.assertEqual(limited.status_code, 429)
        self.assertIn("Retry-After", limited.headers)

    def test_unconfigured_service_answers_nobody(self):
        with patch.dict(os.environ, {"ACCESS_TOKEN": "", "JWT_SECRET": ""}):
            self.assertEqual(self.login().status_code, 503)
            self.assertEqual(self.client.post("/chat", json={"message": "hi"}, headers={"Authorization": "Bearer x"}).status_code, 503)

    # ---- session tokens ------------------------------------------------------------------------------------

    def test_chat_requires_a_valid_token_and_a_rejected_request_never_reaches_the_model(self):
        key, now = auth._key(), int(time.time())
        good = {"sub": "CST-1001", "ver": "demo", "iss": auth.ISSUER, "aud": "customer", "iat": now, "exp": now + 60}
        bad = {
            "none": "",
            "garbage": "Bearer not-a-token",
            "expired": "Bearer " + jwt.encode({**good, "exp": now - 10}, key, algorithm="HS256"),
            "wrong audience": "Bearer " + jwt.encode({**good, "aud": "staff"}, key, algorithm="HS256"),
            "wrong issuer": "Bearer " + jwt.encode({**good, "iss": "someone-else"}, key, algorithm="HS256"),
            "wrong key": "Bearer " + jwt.encode(good, b"another-key-another-key-another-key", algorithm="HS256"),
            "no expiry": "Bearer " + jwt.encode({k: v for k, v in good.items() if k != "exp"}, key, algorithm="HS256"),
            "unknown customer": "Bearer " + jwt.encode({**good, "sub": "CST-9999"}, key, algorithm="HS256"),
            "alg none": "Bearer " + jwt.encode(good, None, algorithm="none"),
        }
        for name, header in bad.items():
            r = self.client.post("/chat", json={"message": FEE}, headers={"Authorization": header} if header else {})
            self.assertEqual(r.status_code, 401, name)
        self.assertEqual(self.model.routed, [])

    def test_refresh_rotates_the_token_and_logout_revokes_it(self):
        first = self.login().json()
        second = self.client.post("/auth/refresh", json={"refresh_token": first["refresh_token"]})
        self.assertEqual(second.status_code, 200)
        self.assertEqual(self.client.post("/auth/refresh", json={"refresh_token": first["refresh_token"]}).status_code, 401)
        self.assertEqual(self.client.post("/auth/logout", json={"refresh_token": second.json()["refresh_token"]}).status_code, 204)
        self.assertEqual(self.client.post("/auth/refresh", json={"refresh_token": second.json()["refresh_token"]}).status_code, 401)

    # ---- chat ----------------------------------------------------------------------------------------------

    def test_chat_answers_and_returns_a_thread_id(self):
        r = self.chat()
        self.assertEqual(r.status_code, 200)
        self.assertIn("$12", r.json()["response"])
        self.assertEqual(r.json()["outcome"], "answer")
        self.assertTrue(r.json()["thread_id"])

    def test_a_handoff_never_claims_a_verified_identity_for_a_demo_session(self):
        body = self.chat(FRAUD).json()
        self.assertEqual(body["outcome"], "escalate")
        record = self.log_events("handoffs.jsonl")[0]
        self.assertEqual(record["customer"]["customer_id"], "CST-1001")
        self.assertEqual((record["customer"]["identity_verified"], record["customer"]["verification"]), (False, "demo"))

    def test_a_customer_id_in_the_body_is_rejected(self):
        r = self.client.post("/chat", json={"message": "hello", "customer_id": "CST-1002"}, headers=self.headers())
        self.assertEqual(r.status_code, 422)

    def test_rate_limit_is_per_customer_and_rejects_before_any_model_call(self):
        with patch.object(service, "RATE_LIMIT", 2):
            self.assertEqual(self.chat().status_code, 200)
            self.assertEqual(self.chat().status_code, 200)
            calls = len(self.model.routed)
            r = self.chat()
            self.assertEqual(r.status_code, 429)
            self.assertIn("Retry-After", r.headers)
            self.assertEqual(len(self.model.routed), calls)
            self.assertEqual(self.chat(customer="CST-1002").status_code, 200)  # another customer has their own allowance

    def test_one_customer_cannot_resume_anothers_thread_by_guessing_its_id(self):
        self.model.route_fn = lambda text: RouteDecision(signals=["explicit_human_request"])
        first = self.chat("I want to talk to a manager.", thread_id="shared", customer="CST-1001").json()
        second = self.chat("I want to talk to a manager.", thread_id="shared", customer="CST-1002").json()
        self.assertTrue(first["handoff_id"] and second["handoff_id"])
        self.assertNotEqual(first["handoff_id"], second["handoff_id"])  # not told "already with our team" about A's case

    # ---- streaming -----------------------------------------------------------------------------------------

    def events(self, response):
        out = []
        for block in response.text.strip().split("\n\n"):
            event, data = block.split("\n", 1)
            out.append((event.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
        return out

    def test_stream_sends_progress_then_one_answer_at_the_end(self):
        r = self.client.post("/chat/stream", json={"message": FEE}, headers=self.headers())
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.headers["content-type"].startswith("text/event-stream"))
        events = self.events(r)
        kinds = [k for k, _ in events]
        self.assertEqual(kinds[-1], "answer")
        self.assertEqual(kinds.count("answer"), 1)
        self.assertTrue(set(kinds[:-1]) == {"progress"} and len(kinds) > 3)
        self.assertIn("Understanding your request", [d["label"] for k, d in events if k == "progress"])
        self.assertIn("$12", events[-1][1]["response"])

    def test_stream_requires_a_token(self):
        self.assertEqual(self.client.post("/chat/stream", json={"message": FEE}).status_code, 401)

    # ---- handoff status ------------------------------------------------------------------------------------

    def test_handoff_status_is_readable_by_its_owner_only(self):
        handoff_id = self.chat(FRAUD).json()["handoff_id"]
        own = self.client.get(f"/handoffs/{handoff_id}", headers=self.headers())
        self.assertEqual(own.status_code, 200)
        self.assertEqual((own.json()["status"], own.json()["priority"], own.json()["queue"]), ("open", "HIGH", "fraud_ops"))
        self.assertEqual(self.client.get(f"/handoffs/{handoff_id}", headers=self.headers("CST-1002")).status_code, 404)
        self.assertEqual(self.client.get("/handoffs/HND-NOPE", headers=self.headers()).status_code, 404)
        self.assertEqual(self.client.get(f"/handoffs/{handoff_id}").status_code, 401)
