# /// script
# requires-python = ">=3.10"
# dependencies = ["PyYAML==6.0.5"]
# ///
"""Tests for sorting failures and for waiting.    uv run --script tests/test_failures.py"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from failures import PERSON, WAIT, WORK, Failure, Waits, classify, scope  # noqa: E402

OK_MSG = {"type": "assistant", "message": {"content": []}}
RETRY = {"type": "system", "subtype": "api_retry", "attempt": 1, "error_status": None, "error": "unknown"}


def call(*evs, code=1, stderr="") -> dict:
    return {"code": code, "stdout": "\n".join(json.dumps(e) for e in evs), "stderr": stderr}


def result(subtype="success", is_error=True, **kw):
    return {"type": "result", "subtype": subtype, "is_error": is_error, **kw}


def limit(**info):
    return {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", **info}}


class ClassifyTests(unittest.TestCase):
    def test_success(self):
        self.assertIsNone(classify(call(OK_MSG, result(is_error=False), code=0)))
        self.assertIsNone(classify({"code": 0, "stdout": "rate limit is fine", "stderr": "warn"}, ["rate limit"]))

    def test_claude_classes(self):
        for name, kind in (("rate_limit", WAIT), ("overloaded", WAIT), ("server_error", WAIT),
                           ("authentication_failed", PERSON), ("billing_error", PERSON), ("model_not_found", PERSON),
                           ("invalid_request", WORK), ("unknown", WORK)):
            with self.subTest(name):
                f = classify(call({"type": "assistant", "error": name}, result()))
                self.assertEqual(f.kind, kind)

    def test_usage_limit_with_reset(self):
        f = classify(call(limit(resetsAt=5000), {"type": "assistant", "error": "rate_limit"}, result()))
        self.assertEqual((f.kind, f.resets_at, f.one_model), (WAIT, 5000, False))
        self.assertEqual(scope("anthropic", "opus", f), "anthropic")

    def test_limit_for_one_model(self):
        f = classify(call(limit(resetsAt=5000, rateLimitType="seven_day_opus"), result()))
        self.assertEqual(scope("anthropic", "opus", f), "anthropic/opus")

    def test_credits_need_the_person(self):
        self.assertEqual(classify(call(limit(errorCode="credits_required"), result())).kind, PERSON)

    def test_no_connection(self):
        self.assertEqual(classify(call(RETRY, RETRY, result())).kind, WAIT)
        self.assertEqual(classify(call(RETRY, code=-1, stderr="timed out")).kind, WAIT)

    def test_recovered_connection_then_turn_limit_is_work(self):
        f = classify(call(RETRY, OK_MSG, result("error_max_turns")))
        self.assertEqual((f.kind, f.reason), (WORK, "error_max_turns"))
        self.assertEqual(classify(call(RETRY, OK_MSG, result("error_during_execution"))).kind, WORK)
        self.assertEqual(classify(call(RETRY, result("error_max_turns"))).kind, WORK)

    def test_allowed_warning_is_no_failure(self):
        ev = {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed_warning", "resetsAt": 9}}
        self.assertEqual(classify(call(ev, result("error_during_execution"))).kind, WORK)

    def test_other_tools_by_pattern(self):
        res = {"code": 1, "stdout": "", "stderr": "x\nsubscriber fell behind\n"}
        self.assertEqual(classify(res, ["fell behind"]).kind, WAIT)
        self.assertEqual(classify(res, person_patterns=["fell behind"]).kind, PERSON)
        self.assertEqual(classify(res).kind, WORK)

    def test_an_answer_is_never_searched(self):
        res = {"code": 1, "stdout": "the code ignores a rate limit", "stderr": "crashed"}
        self.assertEqual(classify(res, ["rate limit"]).kind, WORK)


class WaitTests(unittest.TestCase):
    def setUp(self):
        self.w = Waits({}, 12 * 3600)

    def test_growing_pauses_until_the_longest_wait(self):
        now, pauses = 1000.0, []
        while self.w.add("p", Failure(WAIT, "overloaded"), now):
            until = self.w.until([("p", None)], now)
            pauses.append((until - now) / 60)
            now = until
        self.assertEqual(pauses[:7], [1, 2, 4, 8, 16, 30, 30])
        self.assertAlmostEqual(sum(pauses), 12 * 60, delta=30)
        self.assertEqual(self.w.data, {}, "a retry by the person starts from the beginning")

    def test_weekly_limit_has_no_maximum(self):
        week = 7 * 86400
        self.assertTrue(self.w.add("p", Failure(WAIT, "limit", 1000 + week), 1000))
        self.assertEqual(self.w.until([("p", "m")], 1000), 1000 + week)

    def test_reset_in_the_past_still_pauses_and_grows(self):
        f = Failure(WAIT, "limit", 500)
        self.w.add("p", f, 1000)
        self.assertEqual(self.w.until([("p", None)], 1000), 1060)
        self.w.add("p", f, 1060)
        self.assertEqual(self.w.until([("p", None)], 1060), 1180)

    def test_reset_in_a_second_waits_a_minute(self):
        self.w.add("p", Failure(WAIT, "limit", 1001), 1000)
        self.assertEqual(self.w.until([("p", None)], 1000), 1060)

    def test_scope(self):
        self.w.add("anthropic/opus", Failure(WAIT, "limit", 9000, True), 1000)
        self.assertIsNone(self.w.until([("anthropic", "sonnet"), ("google", None)], 1000))
        self.assertEqual(self.w.until([("anthropic", "sonnet"), ("anthropic", "opus")], 1000), 9000)
        self.w.succeeded("anthropic", "sonnet")
        self.assertIn("anthropic/opus", self.w.data)
        self.w.succeeded("anthropic", "opus")
        self.assertEqual(self.w.data, {})


class PatternTests(unittest.TestCase):
    def test_patterns_also_count_for_an_error_that_claude_reports_without_events(self):
        out = json.dumps({"type": "result", "subtype": "success", "is_error": True, "result": "usage limit reached"})
        res = {"code": 1, "stdout": out, "stderr": ""}
        self.assertEqual(classify(res).kind, WORK)
        self.assertEqual(classify(res, ["usage limit"]).kind, WAIT)
        self.assertEqual(classify(res, (), ["usage limit"]).kind, PERSON)


if __name__ == "__main__":
    unittest.main(verbosity=2)
