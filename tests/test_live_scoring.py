"""Budget controls must hold before the first network byte is sent."""
import contextlib
import io
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

import live_scoring as live


class CloudScoringTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "budget.sqlite"
        env = mock.patch.dict(os.environ, {
            "ROBOSIFT_SCORER":"openai", "ROBOSIFT_BUDGET_DB":str(self.path),
            "ROBOSIFT_BUDGET_USD":"0.05", "OPENAI_API_KEY":"test-value",
        }, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.command("init-budget")

    def command(self, name):
        with contextlib.redirect_stdout(io.StringIO()):
            live.admin(name)

    def usage(self):
        with live.database() as db:
            return live.totals(db)

    def test_new_settings_precede_legacy_aliases_and_keep_existing_ledger(self):
        live.reserve(180)
        for name in ("BUDGET_USD", "BUDGET_DB", "SCORER"):
            os.environ["TAKECHECK_" + name] = os.environ.pop("ROBOSIFT_" + name)
        self.assertEqual(live.provider(), "openai")
        self.assertEqual(self.usage()[1], live.worst_cost(180))
        os.environ.update(ROBOSIFT_BUDGET_USD="0.01", ROBOSIFT_SCORER="local",
                          ROBOSIFT_BUDGET_DB=str(self.path.with_name("missing.sqlite")))
        self.assertEqual(live.provider(), "local")
        self.assertEqual(live.budget_limit(), live.CENT)
        with self.assertRaises(live.ScoringUnavailable):
            self.usage()
        os.environ["ROBOSIFT_BUDGET_USD"] = ""
        with self.assertRaises(live.ScoringUnavailable):
            live.budget_limit()

    def test_reservation_precedes_network_and_reconciles_actual_tokens(self):
        def provider(key, request):
            self.assertEqual(key, "test-value")
            self.assertEqual(request["model"], live.MODEL)
            self.assertEqual(request["service_tier"], "default")
            self.assertFalse(request["store"])
            self.assertEqual(request["max_completion_tokens"], 180)
            self.assertEqual(self.usage()[1], live.worst_cost(180))
            return {"model":live.MODEL, "service_tier":"default",
                    "usage":{"prompt_tokens":1222,"completion_tokens":37},
                    "choices":[{"finish_reason":"stop","message":{"content":'{"outcome":"success"}'}}]}
        with mock.patch.object(live, "send_request", side_effect=provider):
            self.assertEqual(live.assess([],180), {"outcome":"success"})
        self.assertEqual(self.usage()[1], 1222 * 150 + 37 * 600)

    def test_parallel_calls_cannot_exceed_limit(self):
        def hold(_):
            try:
                live.reserve(260)
                return True
            except live.ScoringUnavailable:
                return False
        with ThreadPoolExecutor(max_workers=12) as pool:
            successful = sum(pool.map(hold, range(30)))
        self.assertEqual(successful, 2)
        self.assertEqual(self.usage()[1], 2*live.worst_cost(260))
        with mock.patch.object(live, "send_request") as send:
            with self.assertRaises(live.ScoringUnavailable):
                live.assess([],260)
            send.assert_not_called()

    def test_interrupted_request_stays_held_through_limit_changes(self):
        with mock.patch.object(live,"send_request",side_effect=live.ScoringUnavailable("Network failure")):
            with self.assertRaises(live.ScoringUnavailable):
                live.assess([],260)
        os.environ["ROBOSIFT_BUDGET_USD"]="0.01"
        self.command("set-budget")
        with self.assertRaises(live.ScoringUnavailable):
            live.check_ready()
        os.environ["ROBOSIFT_BUDGET_USD"]="0.10"
        with self.assertRaises(live.ScoringUnavailable):
            self.command("init-budget")
        with self.assertRaises(live.ScoringUnavailable):
            live.check_ready()
        self.command("set-budget")
        live.check_ready()
        self.assertEqual(self.usage()[1], live.worst_cost(260))

    def test_unexpected_tier_pauses_further_calls(self):
        reply={"model":live.MODEL,"service_tier":"priority","usage":{"prompt_tokens":20,"completion_tokens":3}}
        with mock.patch.object(live,"send_request",return_value=reply) as send:
            for _ in range(2):
                with self.assertRaises(live.ScoringUnavailable):
                    live.assess([],180)
            self.assertEqual(send.call_count,1)
        self.assertTrue(self.usage()[2])

    def test_missing_budget_never_spends_or_starts_fresh(self):
        self.path.unlink()
        with mock.patch.object(live,"send_request") as send:
            with self.assertRaises(live.ScoringUnavailable):
                live.assess([],260)
            send.assert_not_called()
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
