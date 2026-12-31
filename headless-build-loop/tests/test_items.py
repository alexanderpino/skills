# /// script
# requires-python = ">=3.10"
# dependencies = ["PyYAML==6.0.5"]
# ///
"""Tests for plans, approval, reviews, marked tasks and dependent items.    uv run --script tests/test_items.py"""
from __future__ import annotations

import json
import unittest

from helpers import TASKS, TWO, LoopCase, claude, en, lc, limit, result, verdict

MARKED = "## 1. First\n- [ ] 1.1 write a\n- [ ] 1.2 [person] look at it\n## 2. Second\n- [ ] 2.1 write b\n- [ ] 2.2 [loop:bench] compare\n"
PLAN = "openspec/changes/one/tasks.md"


class Approval(LoopCase):
    CHANGES = {"one": TASKS, "two": TASKS}

    def test_ask_goes_on_with_other_items_and_ends_with_3(self):
        self.configure(approval={"plan": "ask"}, roadmap={"depends_on": {"two": ["one"]}})
        self.change("three", TASKS)
        self.save("three")
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.calls, [], "no builder starts")
        self.assertEqual([q["item"] for q in self.inbox("approval")], ["openspec/one", "openspec/three"])
        self.assertIn("openspec/one: approval", self.e.message)
        self.assertIn("openspec/two: waits for openspec/one", self.e.message)
        self.ask("approve", "one")
        self.assertEqual(self.loop(), 3)
        self.done("one")
        self.assertEqual([q["item"] for q in self.inbox("approval")], ["openspec/three", "openspec/two"])

    def test_request_for_approval_is_never_lost(self):
        self.configure(approval={"plan": "ask"})
        only = {"openspec/one"}
        self.loop(only=only)
        self.ask("retry")
        self.loop(only=only)
        self.assertEqual(len(self.inbox("approval")), 1, "closed by the retry, so asked again")
        self.ask("reject", why="no")
        self.on_claude = lambda call: claude()  # changes nothing
        self.loop(only=only)
        self.assertEqual(self.st()["reason"], "approval")
        self.assertEqual(len(self.inbox("approval")), 1)

    def test_approval_during_a_run(self):
        self.configure(approval={"plan": "ask"})
        self.assertEqual(self.loop(), 3)
        self.ask("approve", "one")
        usual = self.on_claude

        def hook(call):
            if call["n"] == 1:
                lc.request(self.p, "approve", item="two")
            return usual(call)

        self.on_claude = hook
        self.assertEqual(self.loop(), 0)
        self.done("two")

    def test_approval_while_another_item_waits(self):
        self.configure(approval={"plan": "ask"}, critics=[{"name": "crit", "provider": "acme", "focus": "x", "command": ["critic"], "wait_patterns": ["busy"]}])
        self.loop()
        self.ask("approve", "one")
        began, told = self.time, []

        def critic(call):
            if call["cwd"].name == "one" and self.time < began + 5 * 3600:
                return result(1, json.dumps({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": began + 5 * 3600}}) +
                              "\n" + json.dumps({"type": "result", "is_error": True}))
            return verdict()

        def pause():
            if self.slept == 10:
                lc.request(self.p, "approve", item="two")
                told.append(self.time)

        self.on_critic, self.on_pause = critic, pause
        self.assertEqual(self.loop(), 0)
        second = next(c for c in self.calls if c["cwd"].name == "two")
        self.assertEqual(second["name"], "claude")
        self.assertEqual(len(told), 1)

    def test_rejected_plan_is_revised_and_asked_again(self):
        self.configure(approval={"plan": "ask"})
        self.loop(only={"openspec/one"})
        self.ask("reject", why="too vague")

        def revise(call):
            if "Phase: revise" in call["prompt"]:
                self.put("openspec/changes/one/proposal.md", "# Change one\n\nMuch clearer.\n", call["cwd"])
                return claude()
            self.work(call)
            return claude()

        self.on_claude = revise
        self.assertEqual(self.loop(only={"openspec/one"}), 3)
        self.assertIn("too vague", self.prompts()[0])
        self.assertEqual(self.st()["reason"], "approval")
        self.ask("approve")
        self.assertEqual(self.loop(only={"openspec/one"}), 0)
        self.assertIn("Much clearer", self.g("show", "autoloop/one:openspec/changes/archive/2026-01-01-one/proposal.md"))
        self.assertEqual(len(self.prompts()), 2, "the revision does not fail the first round")

    def test_plan_that_changes_after_approval(self):
        self.on_run_tests = lambda call: result(1, "x")
        self.configure(approval={"plan": "ask"}, rounds={"max": 1})
        self.loop(only={"openspec/one"})
        self.ask("approve")
        self.loop(only={"openspec/one"})
        self.assertEqual(self.st()["reason"], "max_rounds")
        self.put("openspec/changes/one/proposal.md", "# Corrected\n")
        self.put(PLAN, TASKS.replace("1.1 write a", "1.1 write z"))
        self.save("corrected")
        self.ask("retry")
        self.assertEqual(self.loop(only={"openspec/one"}), 3)
        self.assertEqual(self.st()["reason"], "approval")
        self.assertIn("write z", self.g("show", f"autoloop/one:{PLAN}"))
        self.assertIsNone(self.st()["approval"])

    def test_feedback_that_was_dealt_with_is_gone(self):
        self.configure(approval={"plan": "ask"})
        only = {"openspec/one"}
        self.loop(only=only)
        self.ask("reject", why="too vague")
        usual = self.on_claude
        self.on_claude = lambda call: self.put("openspec/changes/one/proposal.md", "# New\n", call["cwd"]) or claude() if call["n"] == 1 else usual(call)
        self.loop(only=only)
        self.ask("approve")
        self.assertEqual(self.loop(only=only), 0)
        self.assertNotIn("too vague", self.prompts()[1])

    def test_plan_changed_in_two_places(self):
        self.configure(approval={"plan": "ask"})
        self.loop(only={"openspec/one"})
        self.ask("reject", why="x")
        self.on_claude = lambda call: self.put("openspec/changes/one/proposal.md", "# Theirs\n", call["cwd"]) or claude()
        self.loop(only={"openspec/one"})
        self.put("openspec/changes/one/proposal.md", "# Mine\n")
        self.save("mine")
        self.ask("retry")
        self.assertEqual(self.loop(only={"openspec/one"}), 3)
        self.assertEqual(self.st()["reason"], "two_plans")
        self.assertIn("autoloop/one", self.st()["message"])
        self.ask("retry")
        self.assertEqual(self.loop(only={"openspec/one"}), 3)
        self.assertEqual(self.st()["reason"], "two_plans", "nobody did anything about it")
        wt = self.top / "mine"  # what the message asks for: both versions together on the branch
        self.g("worktree", "prune")
        self.g("worktree", "add", "-qf", str(wt), "autoloop/one")
        self.put("openspec/changes/one/proposal.md", "# Mine and theirs\n", wt)
        self.save("together", wt)
        self.g("worktree", "remove", str(wt))
        self.on_claude = lambda call: LoopCase.on_claude(self, call)
        self.ask("retry")
        self.assertEqual(self.loop(only={"openspec/one"}), 3)
        self.assertEqual(self.st()["reason"], "approval")
        self.ask("approve")
        self.assertEqual(self.loop(only={"openspec/one"}), 0)
        self.assertIn("Mine and theirs", self.g("show", "autoloop/one:openspec/changes/archive/2026-01-01-one/proposal.md"))

    def test_same_plan_in_two_places(self):
        self.configure(approval={"plan": "ask"})
        only = {"openspec/one"}
        self.loop(only=only)
        self.ask("reject", why="x")
        self.on_claude = lambda call: self.put("openspec/changes/one/proposal.md", "# Same\n", call["cwd"]) or claude()
        self.loop(only=only)
        self.put("openspec/changes/one/proposal.md", "# Same\n")
        self.save("same")
        self.ask("retry")
        self.assertEqual(self.loop(only=only), 3)
        self.assertEqual(self.st()["reason"], "approval")

    def test_retry_without_a_new_plan_keeps_the_revision(self):
        self.configure(approval={"plan": "critic"}, rounds={"max": 1}, roadmap={"order": ["one"]})
        self.on_critic = lambda call: verdict(("high", "vague")) if call["n"] == 1 else verdict(earlier=[("crit-1", "resolved")])
        self.on_run_tests = lambda call: result(1, "x")

        def hook(call):
            if "Phase: revise" in call["prompt"]:
                self.put("openspec/changes/one/proposal.md", "# Revised\n", call["cwd"])
            else:
                self.work(call)
            return claude()

        self.on_claude = hook
        self.loop(only={"openspec/one"})
        approval = self.st()["approval"]
        self.assertEqual(approval["by"], "critic")
        self.on_run_tests = lambda call: None
        self.ask("retry")
        self.assertEqual(self.loop(only={"openspec/one"}), 0)
        self.assertEqual(self.st()["approval"], approval)

    def test_critic_scores_are_not_averaged(self):
        self.configure(approval={"plan": "critic", "pass_score": 9, "max_rounds": 1}, critics=[
            {"name": n, "provider": n, "focus": "x", "command": [n]} for n in ("aa", "bb")], review={"levels": {"normal": {"critics": 2}}})
        self.on_aa, self.on_bb = (lambda c: verdict(score=10)), (lambda c: verdict(("low", "meh"), score=7, verdict="pass"))
        self.assertEqual(self.loop(only={"openspec/one"}), 3)
        self.assertEqual(self.st()["reason"], "plan_not_approved")
        self.assertIn("meh", self.st()["message"])
        for c in self.calls:
            self.assertNotRegex(c["prompt"], r"pass_score|\b9\b")
        self.ask("approve")
        self.on_bb = lambda c: verdict()
        self.assertEqual(self.loop(only={"openspec/one"}), 0)

    def test_high_score_with_a_blocking_finding(self):
        self.configure(approval={"plan": "critic", "max_rounds": 1})
        self.on_critic = lambda call: verdict(("high", "hole"), score=9.5)
        self.assertEqual(self.loop(only={"openspec/one"}), 3)
        self.assertEqual(self.st()["reason"], "plan_not_approved")

    def test_config_that_changes_during_a_run(self):
        self.put("autoloop.yaml", "approval: {plan: ask}\n")
        self.configure(approval={"plan": "ask"})
        e = self.engine()
        self.put("autoloop.yaml", "approval: {plan: auto}\n")
        self.g("add", "-A")
        self.g("commit", "-qm", "c")
        self.assertEqual(e.run(), 3)
        self.assertEqual(self.calls, [])
        self.assertIn("next run", self.inbox("note")[0]["text"])


    def test_critics_that_must_wait_hold_other_items_too(self):
        self.configure(critics=[{"name": "crit", "provider": "acme", "focus": "x", "command": ["critic"], "wait_patterns": ["busy"]}])
        times = []

        def critic(call):
            times.append(self.time)
            return result(1, "", "busy") if len(times) < 3 else verdict()

        def pause():
            waiting = {w["item"]: w["for"] for w in json.loads((self.p / ".autoloop/status.json").read_text(encoding="utf-8"))["waiting"]}
            if len(waiting) == 2:
                seen.append(waiting)

        self.on_critic, self.on_pause, seen = critic, pause, []
        self.assertEqual(self.loop(), 0)
        self.assertGreater(times[1] - times[0], 30, "the second item does not try the same provider meanwhile")
        self.assertEqual(seen[0], {"openspec/one": "acme", "openspec/two": "acme"})


class PlanFiles(LoopCase):
    CHANGES = {"one": None}

    def test_item_without_a_task_list(self):
        self.configure(approval={"plan": "ask"}, task_commands={"bench": "bench"})

        def hook(call):
            if "Phase: prepare" in call["prompt"]:
                self.put(PLAN, TASKS, call["cwd"])
            else:
                self.work(call)
            return claude()

        self.on_claude = hook
        self.assertEqual(self.loop(), 3)
        self.assertIn("`bench`", self.prompts()[0])
        self.assertEqual(self.st()["reason"], "approval")
        self.assertEqual(self.messages(), ["Change one - plan"])
        self.ask("approve")
        self.assertEqual(self.loop(), 0)

    def test_waiting_is_no_attempt_to_prepare(self):
        def hook(call):
            if call["n"] == 1:
                return limit(self.time + 60)
            if call["n"] == 3:
                self.put(PLAN, TASKS, call["cwd"])
            elif call["n"] > 3:
                self.work(call)
            return claude()

        self.on_claude = hook
        self.assertEqual(self.loop(), 0)

    def test_two_marked_tasks_with_one_number(self):
        self.put(PLAN, "## A\n- [ ] 1. write a\n- [ ] 2. [loop:x] one\n## B\n- [ ] 1. write b\n- [ ] 2. [loop:y] two\n")
        self.save("numbers")
        self.configure(task_commands={"x": "x", "y": "y"})
        self.assertEqual(self.loop(), 3)
        self.assertEqual((self.st()["reason"], self.calls), ("plan_problem", []))
        self.assertIn("2", self.st()["message"])

    def test_prepare_fails_twice(self):
        self.on_claude = lambda call: claude()
        self.assertEqual(self.loop(), 3)
        self.assertEqual((self.st()["reason"], len(self.calls)), ("prepare_failed", 2))

    def test_uncommitted_plan(self):
        self.put(PLAN, TASKS)
        self.assertEqual(self.loop(), 3)
        self.assertIn(PLAN, self.st()["blocked"])
        self.assertEqual(self.g("branch", "--list", "autoloop/*"), "")

    def test_item_that_is_already_ticked(self):
        self.put(PLAN, TASKS.replace("[ ]", "[x]"))
        self.save("ticked")
        self.assertEqual(self.loop(), 0)
        self.assertEqual(self.names(), ["spec-validate", "run-tests", "critic", "archive"])


class Reviews(LoopCase):
    def test_fix_after_a_blocking_finding(self):
        self.on_critic = lambda call: verdict(("high", "leaks memory"), ("low", "a nit")) if call["n"] == 1 else verdict(earlier=[("crit-1", "resolved")])
        self.assertEqual(self.loop(), 0)
        fix = self.prompts()[1]
        self.assertIn("Phase: fix", fix)
        self.assertIn("must be fixed] leaks memory", fix)
        self.assertIn("optional] a nit", fix)
        again = self.prompts("critic")[1]
        self.assertIn("crit-1 [high] leaks memory", again)
        self.assertIn("+fix = 2", again)
        self.assertNotIn("+a = 1", again)
        self.assertEqual(self.messages(), ["Change one - 1. First", "Change one - fix", "Change one - finish"])

    def test_finding_that_is_not_mentioned_stays_open_until_the_limit(self):
        self.configure(rounds={"max_fix": 2, "stall_after": 9})
        self.on_critic = lambda call: verdict(("high", "leak")) if call["n"] == 1 else verdict()
        self.assertEqual(self.loop(), 3)
        self.assertEqual((self.st()["reason"], self.st()["fixes"]), ("max_fixes", 2))

    def test_same_finding_after_every_fix_asks_the_stuck_advisor(self):
        self.configure(advisors=[{"name": "arch", "provider": "acme", "command": ["adviser"], "when": ["stuck"]}],
                       rounds={"max_fix": 9, "stall_after": 2}, validators=[{"name": "e", "run": "run-end", "at": "end"}])
        self.on_adviser = lambda call: "look at the cause"
        self.on_run_end = lambda call: result(1, "never good")
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "stalled")
        self.assertEqual(self.names().count("adviser"), 1)
        self.assertLess(self.st()["fixes"], 9)

    def test_failing_check_in_a_fix_round_keeps_the_reason(self):
        self.on_critic = lambda call: verdict(("high", "leaks memory")) if call["n"] == 1 else verdict(earlier=[("crit-1", "resolved")])
        self.on_run_tests = lambda call: result(1, "broke a test") if call["n"] == 2 else None
        self.assertEqual(self.loop(), 0)
        for text in ("leaks memory", "broke a test"):
            self.assertIn(text, self.prompts()[2])
        self.assertNotIn("broke a test", self.prompts()[1])

    def test_fix_without_changes_asks_the_critic_again(self):
        self.on_critic = lambda call: verdict(("high", "leak")) if call["n"] == 1 else verdict(earlier=[("crit-1", "withdrawn")])
        usual = self.on_claude
        self.on_claude = lambda call: claude() if "Phase: fix" in call["prompt"] else usual(call)
        self.assertEqual(self.loop(), 0)
        self.assertIn("nothing changed since", self.prompts("critic")[1])
        self.assertEqual(len(self.messages()), 2)

    def test_final_check_that_never_passes(self):
        self.configure(validators=[{"name": "tests", "run": "run-tests"}, {"name": "last", "run": "last", "at": "end"}], rounds={"max_fix": 2, "stall_after": 9})
        self.on_last = lambda call: result(1, "z" * call["n"])
        self.assertEqual(self.loop(), 3)
        self.assertEqual((self.st()["reason"], self.names().count("critic")), ("max_fixes", 0))

    def test_unusable_answers(self):
        self.on_critic = lambda call: "looks fine!"
        self.assertEqual(self.loop(), 3)
        self.assertEqual((self.st()["reason"], self.names().count("critic")), ("critic_errors", 2))
        self.on_critic = lambda call: "hm" if call["n"] == 3 else verdict()
        self.ask("retry")
        self.assertEqual(self.loop(), 0)

    def test_only_the_failed_part_is_asked_again(self):
        self.configure(review={"part_chars": 2000})
        usual = self.on_claude
        self.on_claude = lambda call: self.put("src/big.py", "".join(f"line {i} {'x' * 40}\n" for i in range(150)), call["cwd"]) or usual(call)
        self.on_critic = lambda call: "hm" if call["n"] == 2 else verdict()
        self.assertEqual(self.loop(), 0)
        import re
        parts = [re.search(r"# Part (\d+) of (\d+)", p).groups() for p in self.prompts("critic")]
        n = int(parts[0][1])
        self.assertGreater(n, 3)
        self.assertEqual([int(k) for k, _ in parts], [1, 2, *range(2, n + 1)])
        self.assertTrue(all("src/big.py: +150" in p for p in self.prompts("critic")))

    def test_critic_that_raises_the_level_is_not_asked_twice(self):
        self.configure(critics=[{"name": n, "provider": n, "focus": "x", "command": [n]} for n in ("aa", "bb")], review={"levels": {"heavy": {"critics": 2}}})
        self.on_aa = lambda call: verdict(("high", "leak"), raise_to="heavy") if call["n"] == 1 else verdict(earlier=[("aa-1", "resolved")])
        self.on_bb = lambda call: verdict()
        self.assertEqual(self.loop(), 0)
        n = [x for x in self.names() if x in ("aa", "bb", "claude")]
        self.assertEqual(n[:4], ["claude", "aa", "bb", "claude"])

    def test_code_heavier_than_the_plan(self):
        self.configure(approval={"plan": "critic"}, critics=[{"name": n, "provider": n, "focus": "x", "command": [n]} for n in ("aa", "bb")],
                       review={"levels": {"heavy": {"critics": 2, "distinct_providers": True}}, "rules": [{"level": "heavy", "paths": ["src/a.py"]}]})
        self.on_aa = self.on_bb = lambda call: verdict()
        self.assertEqual(self.loop(), 0)
        self.assertEqual(self.names().count("aa"), 2)
        self.assertEqual(self.names().count("bb"), 1)
        self.assertIn("Why: because", self.prompts("bb")[0])
        self.assertIn('src/a.py', self.st()["levels"]["code"]["rule"])

    def test_critic_raises_and_person_lowers(self):
        self.configure(critics=[{"name": n, "provider": n, "focus": "x", "command": [n]} for n in ("aa", "bb")], review={"levels": {"heavy": {"critics": 2}}})
        self.on_aa = lambda call: verdict(raise_to="heavy")
        self.on_bb = lambda call: verdict(raise_to="light")
        self.assertEqual(self.loop(), 0)
        self.assertEqual((self.names().count("aa"), self.names().count("bb"), self.st()["levels"]["code"]["level"]), (1, 1, "heavy"))
        self.assertIn("level_request_ignored", (self.p / ".autoloop/journal.jsonl").read_text())
        self.setUp()
        self.configure(critics=[{"name": n, "provider": n, "focus": "x", "command": [n]} for n in ("aa", "bb")], review={"levels": {"heavy": {"critics": 2}}},
                       approval={"plan": "ask"})
        self.loop()
        self.ask("level", level="light", why="only a typo")
        self.ask("approve")
        self.on_aa = lambda call: verdict(raise_to="heavy")
        self.assertEqual(self.loop(), 0)
        self.assertNotIn("bb", self.names())
        self.assertIn("only a typo", self.st()["levels"]["code"]["rule"])


class Marked(LoopCase):
    CHANGES = {"one": MARKED}

    def setUp(self):
        super().setUp()
        self.configure(task_commands={"bench": "bench"})
        self.on_bench = lambda call: f"3.{call['n']} ms\n"

    def test_loop_task_and_person_task(self):
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.names(), ["claude", "spec-validate", "run-tests", "claude", "spec-validate", "run-tests", "bench", "critic"])
        self.assertNotIn("[person]", self.prompts()[0])
        self.assertNotIn("[loop:bench]", self.prompts()[1])
        self.assertIn("3.1 ms", self.prompts("critic")[0])
        self.assertEqual(self.st()["reason"], "person_task")
        (q,) = self.inbox("person_task")
        for word in ("look at it", "autoloop/one", self.g("rev-parse", "--short=10", "autoloop/one"), "worktrees"):
            self.assertIn(word, q["text"])
        self.assertTrue((self.top / ".autoloop-worktrees/proj/autoloop/one/src/b.py").exists(), "something to look at")
        self.ask("close", task="1.2", why="fine")
        self.assertEqual(self.loop(), 0)
        plan = self.g("show", "autoloop/one:openspec/changes/archive/2026-01-01-one/tasks.md")
        self.assertNotIn("[ ]", plan, "ticked before the list was moved")
        self.assertFalse((self.top / ".autoloop-worktrees").exists())

    def test_person_rejects_and_is_asked_again(self):
        self.loop()
        self.ask("reject", task="1.2", why="wrong colour")
        self.assertEqual(self.loop(), 3)
        self.assertIn("wrong colour", self.prompts()[2])
        self.assertEqual(self.names().count("bench"), 2, "measured again after the fix")
        self.assertIn("3.2 ms", self.prompts("critic")[1])
        self.assertEqual(len(self.inbox("person_task")), 1)
        with self.assertRaises(ValueError):
            self.ask("close", task="2.2")
        with self.assertRaises(ValueError):
            self.ask("close", task="9.9")
        self.ask("close", task="1.2")
        self.assertEqual(self.loop(), 0)

    def test_closed_task_stays_closed_after_a_fix(self):
        self.put(PLAN, MARKED.replace("- [ ] 2.2 [loop:bench] compare\n", "- [ ] 2.2 [person] listen\n"))
        self.save("two for the person")
        self.loop()
        self.ask("close", task="1.2")
        self.ask("reject", task="2.2", why="too loud")
        self.assertEqual(self.loop(), 3)
        self.assertEqual(["listen" in q["text"] for q in self.inbox("person_task")], [True])

    def test_open_task_points_at_the_fixed_commit(self):
        self.put(PLAN, MARKED.replace("[loop:bench] compare", "[person] listen"))
        self.save("two for the person")
        self.loop()
        self.ask("reject", task="1.2", why="x")
        self.loop()
        head = self.g("rev-parse", "--short=10", "autoloop/one")
        self.assertEqual([head in q["text"] for q in self.inbox("person_task")], [True, True])

    def test_failing_loop_task_starts_a_fix(self):
        self.on_bench = lambda call: result(1, "slower!") if call["n"] == 1 else "ok"
        self.loop()
        self.assertIn("slower!", self.prompts()[2])
        self.assertEqual(self.names().count("critic"), 1)

    def test_loop_task_that_changes_files(self):
        def bench(call):
            self.put("README.md", "results\n", call["cwd"])
            self.put("out.csv", "1\n", call["cwd"])

        self.on_bench = bench
        self.loop()
        self.assertEqual(self.st()["reason"], "person_task")
        self.assertIn("`bench` changed files, which were put back: README.md", "\n".join(self.st()["notes"]))
        self.assertEqual((self.top / ".autoloop-worktrees/proj/autoloop/one/README.md").read_text(), "readme\n")

    def test_builder_ticks_a_marked_task(self):
        def cheat(call):
            self.work(call)
            f = call["cwd"] / PLAN
            if call["n"] == 1:
                f.write_text(f.read_text().replace("[ ] 1.2", "[x] 1.2"), newline="\n")
            return claude()

        self.on_claude = cheat
        self.loop()
        self.assertIn("[person] look at it", self.prompts()[1])

    def test_unknown_command_is_never_run(self):
        self.configure(task_commands={"bench": None, "other": "x"})
        self.cfg["task_commands"].pop("bench")
        self.assertEqual(self.loop(), 3)
        self.assertEqual((self.st()["reason"], self.calls), ("plan_problem", []))
        self.assertIn("task 2.2", self.st()["message"])


class Finalizing(LoopCase):
    def setUp(self):
        super().setUp()
        self.configure(frameworks={"openspec": {"finalize": ["archive {name}", "write-index"]}},
                       validators=[{"name": "tests", "run": "run-tests"}, {"name": "links", "run": "links", "at": "finalize"}])
        self.on_write_index = lambda call: self.put("openspec/INDEX.md", "archived: " + ",".join(
            p.name for p in (call["cwd"] / "openspec/changes/archive").iterdir()) + "\n", call["cwd"])

    def test_two_commands_one_commit(self):
        self.on_links = lambda call: self.put(".coverage", "x", call["cwd"])
        self.assertEqual(self.loop(), 0)
        self.assertEqual(self.names()[-3:], ["archive", "write-index", "links"])
        files = self.g("show", "--name-only", "--no-renames", "--format=", "autoloop/one")
        self.assertIn("openspec/INDEX.md", files)
        self.assertIn("openspec/changes/archive/2026-01-01-one/tasks.md", files)
        self.assertNotIn(".coverage", files)

    def test_failing_check_commits_nothing_and_a_retry_starts_clean(self):
        self.on_links = lambda call: result(1, "dead link")
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "finalize_failed")
        self.assertIn("dead link", self.st()["message"])
        self.assertEqual(self.messages(), ["Change one - 1. First"])
        patch = next((self.p / ".autoloop/items/openspec_one").rglob("result.patch"))
        self.assertIn("INDEX.md", patch.read_text())
        self.on_links = lambda call: None
        self.ask("retry")
        self.assertEqual(self.loop(), 0)
        self.assertEqual(len(self.messages()), 2)

    def test_killed_between_two_commands(self):
        for where in ("on_archive", "on_write_index"):
            with self.subTest(where):
                self.setUp()
                self.killed(where, after=True)
                self.assertEqual(self.loop(), 0)
                self.assertEqual(self.names().count("archive"), 2)
                self.assertEqual(self.messages(), ["Change one - 1. First", "Change one - finish"])
                self.assertEqual(self.g("show", "autoloop/one:openspec/INDEX.md"), "archived: 2026-01-01-one")

    def test_command_that_touches_code(self):
        for rel in ("src/old.py", "src/new.py"):
            with self.subTest(rel):
                self.setUp()
                self.on_write_index = lambda call: self.put(rel, "x\n", call["cwd"])
                self.assertEqual(self.loop(), 3)
                self.assertEqual(self.st()["reason"], "finalize_failed")
                self.assertIn(rel, self.st()["message"])


class Dependencies(LoopCase):
    CHANGES = {"a": TASKS, "b": TWO, "c": TASKS}

    def deps(self, **kw):
        self.configure(roadmap={"depends_on": kw})

    def test_plan_missing_from_the_dependency(self):
        self.deps(c=["a"])
        self.loop(only={"openspec/a"})
        self.change("late", TASKS)
        self.save("a plan that the branch of a does not have")
        self.deps(late=["a"], c=["b"])
        self.assertEqual(self.loop(only={"openspec/late"}), 3)
        self.assertIn("autoloop/a, from which it starts, does not hold its plan openspec/changes/late", self.st("late")["blocked"])
        self.g("merge", "-q", "autoloop/a")
        self.assertEqual(self.loop(only={"openspec/late"}), 0)

    def test_open_item_goes_on_at_the_limit(self):
        self.configure(limits={"max_open_items": 1})
        self.on_critic = lambda call: verdict(("high", "x")) if call["n"] == 1 else verdict(earlier=[("crit-1", "resolved")])
        self.assertEqual(self.loop(), 3)
        self.done("a")
        self.assertIn("fix = ", self.g("show", "autoloop/a:src/fix.py"))
        self.assertIsNone(self.st("b")["branch"])

    def test_own_folder_and_branch_names(self):
        self.configure(workspace={"root": str(self.top / "trees"), "branch": "work/{kind}/{name}"})
        seen = []
        self.on_run_tests = lambda call: seen.append(call["cwd"])
        self.assertEqual(self.loop(only={"openspec/a"}), 0)
        self.assertEqual(seen[0], self.top / "trees/work/openspec/a")
        self.assertEqual(self.st("a")["branch"], "work/openspec/a")
        self.assertTrue((self.top / "trees").exists(), "the person's own folder stays")
        self.assertEqual(list((self.top / "trees").iterdir()), [])

    def test_one_unmerged_dependency(self):
        self.deps(b=["a"], c=["b"])
        self.assertEqual(self.loop(), 0)
        self.assertEqual(self.messages("autoloop/b", "autoloop/a"), ["Change b - 1. First", "Change b - 2. Second", "Change b - finish"])
        b = [c["prompt"] for c in self.calls if c["name"] == "critic" and c["cwd"].name == "b"]
        self.assertNotIn("changes/a/", "".join(b))
        self.assertTrue(self.g("merge-base", "--is-ancestor", "autoloop/b", "autoloop/c") == "")

    def test_two_separate_branches_need_the_person(self):
        self.deps(c=["a", "b"])
        self.assertEqual(self.loop(), 3)
        self.assertIn("merge autoloop/a and autoloop/b", self.st("c")["blocked"])
        for n in "ab":
            self.g("merge", "-q", "--squash", f"autoloop/{n}", check=False)
            if n == "b":
                self.g("checkout", "--theirs", ".", check=False)
            self.g("add", "-A")
            self.g("commit", "-qm", f"squash {n}")
        self.assertEqual(self.loop(), 0, self.st("c")["blocked"])
        self.assertEqual(self.g("merge-base", "autoloop/c", "main"), self.g("rev-parse", "main"))

    def test_merge_that_cannot_be_seen(self):
        self.deps(c=["a"])
        self.loop(only={"openspec/a"})
        self.g("merge", "-q", "--squash", "autoloop/a")
        self.put("src/a.py", "changed while merging\n")
        self.save("squash with a change")
        self.g("branch", "-D", "autoloop/a")
        self.assertEqual(self.loop(only={"openspec/c"}), 3)
        self.assertIn("integrated openspec/a", self.st("c")["blocked"])
        self.ask("integrated", "a")
        self.assertEqual(self.loop(only={"openspec/c"}), 0)

    def test_limit_holds_for_items_approved_together(self):
        for n in "de":
            self.change(n, TASKS)
        self.save("five")
        self.configure(approval={"plan": "ask"}, limits={"max_open_items": 2})
        self.assertEqual(self.loop(), 3)
        for n in "abcde":
            self.ask("approve", n)
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.e.open_items(), ["openspec/a", "openspec/b"])
        self.assertIn("max_open_items", self.st("c")["blocked"])

    def test_limit_counts_an_item_that_waits_before_its_first_commit(self):
        self.configure(limits={"max_open_items": 1})
        usual, until = self.on_claude, self.time + 600
        self.on_run_tests = lambda call: result(1, "again") if call["n"] == 1 else None
        self.on_claude = lambda call: limit(until) if call["n"] == 2 else usual(call)
        self.loop()
        self.done("a")
        self.assertEqual({c["cwd"].name for c in self.calls if c["name"] == "claude"}, {"a"})

    def test_limit_of_open_items(self):
        self.change("d", TASKS)
        self.save("d")
        self.configure(limits={"max_open_items": 3}, rounds={"max": 1})
        self.on_run_tests = lambda call: result(1, "x") if call["cwd"].name == "c" and call["n"] else None
        self.on_claude_was = self.on_claude
        self.assertEqual(self.loop(), 3)
        self.assertEqual([self.st(n)["status"] for n in "abcd"][:2], ["done", "done"])
        self.done("d")  # c has no commit yet, so it is not open
        self.change("e", TASKS)
        self.save("e")
        self.assertEqual(self.loop(), 3)
        self.assertIsNone(self.st("e")["branch"])
        self.assertIn("max_open_items", self.st("e")["blocked"])
        for b in "abd":
            self.assertIn(f"autoloop/{b}", self.e.message)
        self.g("merge", "-q", "autoloop/a")
        self.g("branch", "mine-1")
        self.assertEqual(self.loop(), 3)
        self.done("e")

    def test_fresh_start_leaves_the_old_branch(self):
        import autoloop
        lc.Inbox(self.p).add("question", "openspec/a", "build", "Old?", "yes")
        self.loop(only={"openspec/a"})
        old = self.g("rev-parse", "autoloop/a")
        en.save_state(self.p, autoloop._fresh(self.p, ["a"]))
        self.assertEqual(self.inbox(), [])
        self.assertEqual(self.loop(only={"openspec/a"}), 0)
        self.assertEqual(self.g("rev-parse", "autoloop/a"), old)
        self.assertEqual(self.st("a")["branch"], "autoloop/a-2")


if __name__ == "__main__":
    unittest.main(verbosity=2)
