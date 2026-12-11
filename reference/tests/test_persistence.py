"""Persistence (ADR-03) against a real PostgreSQL: conversations, handoffs, follow-ups and refresh tokens survive a restart,
retention removes only old conversations, and an unreachable database falls back to memory without stopping the agent."""
import os
import time
import unittest
from unittest.mock import patch

from agent import db, graph, log
from agent.config import load_settings
from service import auth
from tests import pg
from tests.fakes import AgentTestCase, RouteDecision

DSN = pg.dsn()


def restart():
    """What a process restart does: drop the pool and the compiled graph, so both are rebuilt from the database."""
    db.close()
    graph.get_graph.cache_clear()


class NoDatabaseTest(unittest.TestCase):
    def test_the_url_is_normalised_and_off_means_off(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test", "DATABASE_URL": "postgres://u:p@h/db"}):
            self.assertEqual(load_settings().database_url, "postgresql://u:p@h/db")
        with patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test", "DATABASE_URL": ""}):
            self.assertEqual((db.status(), db.enabled()), ("off", False))
            self.assertIsNone(db.find_handoff("HND-1"))

    def test_an_unreachable_database_falls_back_to_memory_and_the_agent_still_answers(self):
        # nothing listens on port 1: startup fails fast, the agent keeps working in memory, and status says so
        env = {"OPENAI_API_KEY": "sk-test", "DATABASE_URL": "postgresql://u:p@127.0.0.1:1/db?connect_timeout=2"}
        with patch.dict(os.environ, env), patch.object(db, "_state", "off"):
            restart()
            self.addCleanup(restart)
            started = time.monotonic()
            saver = db.checkpointer()
            self.assertEqual(type(saver).__name__, "InMemorySaver")
            self.assertEqual(db.status(), "unavailable")
            self.assertLess(time.monotonic() - started, 30)


@unittest.skipUnless(DSN, "no PostgreSQL available (set TEST_DATABASE_URL or install requirements-dev.txt)")
class PostgresPersistenceTest(AgentTestCase):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, {"DATABASE_URL": DSN})
        env.start()
        self.addCleanup(env.stop)
        restart()
        db.checkpointer()  # connect and create our tables and the checkpoint tables
        with db.pool().connection() as conn:
            for table in ("handoffs", "handoff_events", "refresh_tokens", "threads", "checkpoints", "checkpoint_blobs", "checkpoint_writes"):
                conn.execute(f"TRUNCATE {table}")
        self.addCleanup(restart)
        auth.reset()

    def test_a_conversation_and_its_open_handoff_survive_a_restart(self):
        self.model.route_fn = lambda text: RouteDecision(sentiment=2, signals=["explicit_human_request"])
        first = self.run_query("I want to talk to a manager.", thread_id="t1")
        self.assertIsNotNone(first["handoff"])
        restart()
        self.model.route_fn = lambda text: RouteDecision(ambiguity="needs_clarification", sentiment=1)
        second = self.run_query("Hello, anyone there?", thread_id="t1")
        self.assertEqual(second["turn_count"], 2)  # the checkpoint came back from the database
        self.assertEqual(second["handoff"]["handoff_id"], first["handoff"]["handoff_id"])
        self.assertIn("added your latest message", second["response"])

    def test_handoffs_and_follow_ups_are_stored_and_found(self):
        self.model.route_fn = lambda text: RouteDecision(sentiment=2, signals=["explicit_human_request"])
        handoff = self.run_query("I want to talk to a manager.", thread_id="t2", customer_id="CST-1001")["handoff"]
        self.model.route_fn = lambda text: RouteDecision(ambiguity="needs_clarification", sentiment=1)
        self.run_query("Is anyone there?", thread_id="t2", customer_id="CST-1001")
        record, follow_ups = log.find_handoff(handoff["handoff_id"])
        self.assertEqual((record["recommended_queue"], follow_ups), ("customer_care_supervisor", 1))
        with db.pool().connection() as conn:
            row = conn.execute("SELECT customer_id, priority FROM handoffs WHERE handoff_id = %s", (handoff["handoff_id"],)).fetchone()
        self.assertEqual(row["customer_id"], "CST-1001")
        self.assertEqual(log.find_handoff("HND-NOPE"), (None, 0))

    def test_refresh_tokens_are_hashed_survive_a_restart_and_work_once(self):
        token = auth.issue_refresh("CST-1001")
        with db.pool().connection() as conn:
            stored = [r["token_hash"] for r in conn.execute("SELECT token_hash FROM refresh_tokens").fetchall()]
        self.assertEqual(len(stored), 1)
        self.assertNotIn(token, stored)  # only a digest is stored
        restart()
        db.pool()
        self.assertEqual(auth.use_refresh(token), "CST-1001")
        self.assertIsNone(auth.use_refresh(token))  # each token is used up by its first refresh
        revoked = auth.issue_refresh("CST-1002")
        auth.revoke_refresh(revoked)
        self.assertIsNone(auth.use_refresh(revoked))

    def test_an_expired_refresh_token_is_refused(self):
        digest = auth._digest("old-token")
        db.store_refresh(digest, "CST-1001", time.time() - 10)
        self.assertIsNone(db.consume_refresh(digest))

    def test_retention_removes_only_old_conversations_and_keeps_handoffs(self):
        self.model.route_fn = lambda text: RouteDecision(sentiment=2, signals=["explicit_human_request"])
        for thread in ("old", "new"):
            self.run_query("I want to talk to a manager.", thread_id=thread, customer_id="CST-1001")
            db.touch_thread(thread, "CST-1001")
        with db.pool().connection() as conn:
            conn.execute("UPDATE threads SET last_seen = now() - interval '100 days' WHERE thread_id = 'old'")
            before = conn.execute("SELECT count(DISTINCT thread_id) AS n FROM checkpoints").fetchone()["n"]
        self.assertEqual(before, 2)
        self.assertEqual(db.purge(90), 1)
        with db.pool().connection() as conn:
            left = [r["thread_id"] for r in conn.execute("SELECT DISTINCT thread_id FROM checkpoints").fetchall()]
            handoffs = conn.execute("SELECT count(*) AS n FROM handoffs").fetchone()["n"]
        self.assertEqual(left, ["new"])
        self.assertEqual(handoffs, 2)  # retention of handoffs follows the bank's record rules, not this job

    def test_the_health_status_makes_no_query(self):
        self.assertEqual(db.status(), "ready")
        with patch.object(db, "pool", side_effect=AssertionError("status must not touch the database")):
            self.assertEqual(db.status(), "ready")


if __name__ == "__main__":
    unittest.main()
