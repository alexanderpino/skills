# /// script
# requires-python = ">=3.10"
# dependencies = ["PyYAML==6.0.5"]
# ///
"""Table test for the order of steps.    uv run --script tests/test_steps.py"""
from __future__ import annotations

import sys
import unittest
from dataclasses import fields
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from steps import DONE, PARK, STEPS, Facts, after  # noqa: E402

OUTCOMES = {
    "workspace": ("ok", "failed"), "prepare": ("ok", "failed"),
    "approve_plan": ("approved", "ask", "refused", "rejected", "error"), "revise": ("ok", "failed"),
    "build": ("ok", "failed"), "fix": ("ok", "failed"), "check": ("ok", "failed"), "commit": ("ok", "failed"),
    "final_checks": ("ok", "failed"), "loop_tasks": ("ok", "failed"), "review": ("ok", "findings", "error"),
    "person_tasks": ("ok", "open", "rejected"), "sync": ("unmoved", "merged", "conflict", "changed"),
    "finalize": ("ok", "failed", "changed"), "integrate": ("merged", "base_moved", "failed", "changed"),
}

# step, outcome, facts that differ from the default, expected
TABLE = [
    ("workspace", "ok", {}, "approve_plan"),
    ("workspace", "ok", {"needs_prepare": True}, "prepare"),
    ("workspace", "failed", {}, "workspace_failed"),
    ("prepare", "ok", {}, "approve_plan"),
    ("prepare", "failed", {}, "prepare"),
    ("prepare", "failed", {"prepares_left": False}, "prepare_failed"),
    ("approve_plan", "approved", {"has_open_group": True}, "build"),
    ("approve_plan", "approved", {}, "final_checks"),  # every task was already ticked
    ("approve_plan", "ask", {}, "approval"),
    ("approve_plan", "refused", {}, "revise"),
    ("approve_plan", "refused", {"revises_left": False}, "plan_not_approved"),
    ("approve_plan", "rejected", {"revises_left": False}, "revise"),
    ("approve_plan", "error", {}, "approve_plan"),
    ("approve_plan", "error", {"review_errors_left": False}, "critic_errors"),
    ("revise", "ok", {}, "approve_plan"),
    ("revise", "failed", {}, "revise_failed"),
    ("build", "ok", {}, "check"),
    ("build", "failed", {}, "build"),
    ("build", "failed", {"rounds_left": False}, "max_rounds"),
    ("build", "failed", {"stalled": True}, "stalled"),
    ("check", "ok", {}, "commit"),
    ("check", "failed", {}, "build"),
    ("check", "failed", {"rounds_left": False}, "max_rounds"),
    ("check", "failed", {"fixing": True, "rounds_left": False}, "fix"),
    ("check", "failed", {"fixing": True, "fixes_left": False}, "max_fixes"),
    ("commit", "ok", {"has_open_group": True}, "build"),
    ("commit", "ok", {}, "final_checks"),
    ("commit", "ok", {"fixing": True, "has_open_group": True}, "final_checks"),
    ("commit", "failed", {}, "build"),
    ("commit", "failed", {"fixing": True}, "fix"),
    ("final_checks", "ok", {}, "loop_tasks"),
    ("final_checks", "failed", {}, "fix"),
    ("final_checks", "failed", {"fixes_left": False}, "max_fixes"),
    ("final_checks", "failed", {"stalled": True}, "stalled"),
    ("loop_tasks", "ok", {}, "review"),
    ("loop_tasks", "failed", {}, "fix"),
    ("fix", "ok", {}, "check"),
    ("fix", "failed", {"fixing": True}, "fix"),
    ("fix", "failed", {"fixing": True, "fixes_left": False}, "max_fixes"),
    ("review", "ok", {}, "person_tasks"),
    ("review", "findings", {}, "fix"),
    ("review", "findings", {"fixes_left": False}, "max_fixes"),
    ("review", "error", {}, "review"),
    ("review", "error", {"review_errors_left": False}, "critic_errors"),
    ("person_tasks", "ok", {}, "finalize"),
    ("person_tasks", "ok", {"integrates": True}, "sync"),
    ("person_tasks", "open", {}, "person_task"),
    ("person_tasks", "rejected", {"fixes_left": False}, "fix"),
    ("sync", "unmoved", {"integrates": True}, "finalize"),
    ("sync", "merged", {"integrates": True}, "final_checks"),
    ("sync", "merged", {"syncs_left": False}, "base_keeps_moving"),
    ("sync", "conflict", {}, "conflict"),
    ("sync", "changed", {"finalized": True}, "final_checks"),
    ("finalize", "changed", {}, "final_checks"),
    ("integrate", "changed", {"finalized": True}, "final_checks"),
    ("final_checks", "failed", {"finalized": True}, "failed_after_finalize"),
    ("review", "findings", {"finalized": True}, "failed_after_finalize"),
    ("person_tasks", "rejected", {"finalized": True}, "failed_after_finalize"),
    ("finalize", "ok", {}, DONE),
    ("finalize", "ok", {"integrates": True}, "integrate"),
    ("finalize", "failed", {}, "finalize_failed"),
    ("integrate", "merged", {}, DONE),
    ("integrate", "base_moved", {}, "sync"),
    ("integrate", "failed", {}, "integrate_failed"),
]


class StepTests(unittest.TestCase):
    def test_table(self):
        for step, outcome, facts, expected in TABLE:
            with self.subTest(step=step, outcome=outcome, **facts):
                nxt, reason = after(step, outcome, Facts(**facts))
                self.assertEqual(reason if nxt == PARK else nxt, expected)

    def test_table_covers_every_step_and_outcome(self):
        self.assertEqual({(s, o) for s in STEPS for o in OUTCOMES[s]}, {(s, o) for s, o, _, _ in TABLE})

    def test_every_combination_of_facts_gives_a_known_step_or_a_reason(self):
        names = [f.name for f in fields(Facts)]
        for values in product((False, True), repeat=len(names)):
            f = Facts(**dict(zip(names, values)))
            for step in STEPS:
                for outcome in OUTCOMES[step]:
                    nxt, reason = after(step, outcome, f)
                    self.assertTrue(nxt in STEPS or nxt == DONE or (nxt == PARK and reason), (step, outcome, f))

    def test_used_up_limits_end_every_loop(self):
        """With every limit used up and nothing but failure, no item goes round for ever."""
        f = Facts(prepares_left=False, revises_left=False, rounds_left=False, fixes_left=False,
                  review_errors_left=False, syncs_left=False)
        for step, outcome in (("prepare", "failed"), ("approve_plan", "refused"), ("approve_plan", "error"),
                              ("build", "failed"), ("check", "failed"), ("commit", "failed"),
                              ("final_checks", "failed"), ("loop_tasks", "failed"), ("review", "findings"),
                              ("review", "error"), ("sync", "merged")):
            self.assertEqual(after(step, outcome, f)[0], PARK, (step, outcome))


if __name__ == "__main__":
    unittest.main(verbosity=2)
