# /// script
# requires-python = ">=3.10"
# dependencies = ["PyYAML==6.0.5"]
# ///
"""What happens after a person stepped in: a commit, a config, a plan or an answer.    uv run --script tests/test_person.py"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
import unittest
from pathlib import Path

from helpers import AUTOCRLF, TASKS, LoopCase, claude, en, lc, limit, result, verdict

PLAN = "openspec/changes/one/tasks.md"
JUDGE = "## 1. First\n- [ ] 1.1 write a\n- [ ] 1.2 [person] judge the water\n"


class Hands(LoopCase):
    def by_hand(self, files: dict, item="one", merge=None):
        """The person commits on the item's branch: in its folder when that is there, else in one of their own."""
        wt = Path(self.st(item)["worktree"])
        own = not (wt / ".git").exists()
        if own:
            wt = self.top / "mine"
            self.g("worktree", "prune")
            self.g("worktree", "add", "-q", str(wt), f"autoloop/{item}")
        if merge:
            self.g("merge", "-q", merge, cwd=wt, check=False)
        for path, text in files.items():
            self.put(path, text, wt)
        self.save("by hand", wt)
        if own:
            self.g("worktree", "remove", str(wt))


class Commits(Hands):
    def test_commit_while_parked_at_any_later_step_is_checked(self):
        """Whatever the item waits for, a new commit goes through the checks before anything else."""
        self.on_critic = lambda call: "no json" if call["n"] < 3 else verdict()
        self.assertEqual(self.loop(), 3)
        self.assertEqual((self.st()["reason"], self.st()["step"]), ("critic_errors", "review"))
        self.by_hand({"src/hand.py": "broken\n"})
        self.on_run_tests = lambda call: result(1, "hand is broken") if (call["cwd"] / "src/hand.py").read_text() == "broken\n" else None
        self.on_claude = lambda call: self.put("src/hand.py", "ok\n", call["cwd"]) or claude()
        self.ask("retry")
        self.assertEqual(self.loop(), 0)
        self.assertIn("hand is broken", self.prompts()[-1])
        self.assertEqual(self.g("show", "autoloop/one:src/hand.py"), "ok")

    def test_commit_while_a_loop_task_waits(self):
        self.put(PLAN, TASKS + "- [ ] 1.2 [loop:bench] compare\n")
        self.save("bench")
        self.configure(task_commands={"bench": "bench"}, rounds={"max_fix": 1})
        self.on_bench = lambda call: result(1, "slow") if call["n"] < 3 else "fast"
        broken = lambda call: result(1, "hand") if (call["cwd"] / "src/hand.py").read_text() == "x\n" else None
        self.assertEqual(self.loop(), 3)
        self.by_hand({"src/hand.py": "x\n"})
        self.on_run_tests = broken
        self.on_claude = lambda call: self.put("src/hand.py", "ok\n", call["cwd"]) or claude()
        self.ask("retry")
        self.assertEqual(self.loop(), 0)
        last = len(self.calls) - 1 - self.names()[::-1].index("bench")
        self.assertIn("run-tests", self.names()[:last])
        self.assertIn("hand", "".join(self.prompts()))

    def test_task_added_to_the_branch_is_built(self):
        self.configure(rounds={"max_fix": 0})
        self.on_critic = lambda call: verdict(("high", "x")) if call["n"] == 1 else verdict(earlier=[("crit-1", "resolved")])
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "max_fixes")
        self.by_hand({PLAN: "## 1. First\n- [x] 1.1 write a\n- [ ] 1.2 write z\n"})
        self.configure(approval={"plan": "ask"})
        self.ask("retry")
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "approval", "the plan is another one now")
        self.ask("approve")
        self.assertEqual(self.loop(), 0)
        self.assertIn("z = ", self.g("show", "autoloop/one:src/z.py"))


class Decided(Hands):
    """The loop never reports success while something that the person decided was not used."""

    def corrected(self):
        self.put(PLAN, TASKS.replace("write a", "write better"))
        self.save("corrected")

    def test_approve_after_correcting_the_plan_in_the_checkout(self):
        self.configure(approval={"plan": "ask"})
        self.loop()
        self.corrected()
        self.ask("approve")
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "approval", "the corrected plan is asked about")
        self.ask("approve")
        self.assertEqual(self.loop(), 0)
        self.assertIn("better = ", self.g("show", "autoloop/one:src/better.py"))

    def test_close_after_correcting_the_plan_in_the_checkout(self):
        self.put(PLAN, JUDGE)
        self.save("judge")
        self.loop()
        self.put(PLAN, JUDGE.replace("write a", "write better"))
        self.save("corrected")
        self.ask("close", task="1.2", why="fine")
        self.assertEqual(self.loop(), 0)
        self.assertIn("better = ", self.g("show", "autoloop/one:src/better.py"))

    def test_answer_after_the_last_round(self):
        self.put(PLAN, JUDGE)
        self.save("judge")
        usual = self.on_claude

        def hook(call):
            if call["n"] == 1:
                lc.Inbox(self.p).add("question", "openspec/one", "build", "Which API?", "v1")
            return usual(call)

        self.on_claude = hook
        self.loop()
        lc.Inbox(self.p).answer(self.inbox("question")[0]["id"], "use v2")
        self.ask("close", task="1.2", why="fine")
        self.assertEqual(self.loop(), 0)
        self.assertIn("Phase: fix", self.prompts()[-1])
        self.assertIn("use v2", self.prompts()[-1])
        self.assertEqual(len(self.prompts()), 2)

    def test_plan_corrected_before_there_were_tasks(self):
        self.g("rm", "-q", PLAN)
        self.g("commit", "-qm", "no tasks yet")
        self.on_claude = lambda call: claude()
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "prepare_failed")
        self.put("openspec/changes/one/proposal.md", "# Clearer\n")
        self.save("clearer")

        def hook(call):
            if "Phase: prepare" in call["prompt"]:
                self.put(PLAN, TASKS, call["cwd"])
            else:
                self.work(call)
            return claude()

        self.on_claude = hook
        self.ask("retry")
        self.assertEqual(self.loop(), 0)

    def test_temporary_files_when_a_retry_changes_the_step(self):
        self.configure(rounds={"max_fix": 0})
        self.on_critic = lambda call: verdict(("high", "x")) if call["n"] == 1 else verdict(earlier=[("crit-1", "resolved")])
        self.loop()
        self.assertEqual(self.st()["step"], "fix")
        self.by_hand({"src/fix.py": "x\n"})
        folders = []
        self.on_run_tests = lambda call: folders.append(Path(call["env"]["TMPDIR"]))
        self.on_critic = lambda call: self.assertFalse(folders[0].exists()) or verdict(earlier=[("crit-1", "resolved")])
        self.ask("retry")
        self.assertEqual(self.loop(), 0)
        self.assertEqual(len(folders), 1)

    def test_loop_killed_while_setup_runs_for_a_corrected_plan(self):
        """The surviving setup is known, and the correction and its approval are not lost."""
        self.configure(approval={"plan": "ask"}, workspace={"setup": ["install"]}, rounds={"max": 1})
        self.on_install = lambda call: None
        self.on_run_tests = lambda call: result(1, "red")
        self.loop()
        self.ask("approve")
        self.loop()
        self.assertEqual(self.st()["reason"], "max_rounds")
        state = en.load_state(self.p)
        self.g("worktree", "remove", "--force", self.st()["worktree"])
        state["items"]["openspec/one"]["ready"] = False
        en.save_state(self.p, state)
        self.corrected()
        self.ask("retry")
        self.killed("on_install")
        self.assertEqual(self.st()["in_flight"]["procs"], [[999_999_999, "gone"]])
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "approval")

    def test_new_list_of_tasks_on_both_sides(self):
        self.g("rm", "-q", PLAN)
        self.g("commit", "-qm", "no tasks yet")
        self.configure(rounds={"max": 1})
        self.on_claude = lambda call: self.put(PLAN, TASKS, call["cwd"]) or claude()
        self.assertEqual(self.loop(), 3)
        self.put(PLAN, "- [ ] 1.1 write mine\n")
        self.save("mine")
        self.ask("retry")
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "two_plans")
        self.g("revert", "--no-edit", "HEAD")
        self.ask("retry")
        self.loop()
        self.assertIsNone(self.st()["two_plans"])

    def test_corrected_setup(self):
        self.put("lock.json", "1\n")
        self.save("lock")
        self.configure(workspace={"setup": ["install"]})
        self.on_install = lambda call: self.put("lock.json", "2\n", call["cwd"])
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "workspace_failed")
        self.on_install = lambda call: None
        self.ask("retry")
        self.assertEqual(self.loop(), 0)

    def test_stopped_while_a_check_left_files(self):
        def leave(call):
            if call["n"] == 2:
                self.put("src/tmp_test/x.txt", "x\n", call["cwd"])
                self.put("src/old.py", "changed by a test\n", call["cwd"])

        self.configure(validators=[{"name": "tests", "run": "run-tests"}, {"name": "end", "run": "run-tests", "at": "end"}])
        self.on_run_tests = leave
        self.killed("on_run_tests", when=lambda call: call["n"] == 2, after=True)
        self.assertEqual(self.loop(), 0)
        self.assertNotIn("tmp_test", self.g("ls-tree", "-r", "--name-only", "autoloop/one"))
        self.assertEqual(self.g("show", "autoloop/one:src/old.py"), "old")
        self.assertTrue(any("x.txt" == p.name for p in (self.p / ".autoloop").rglob("*")), "kept aside")

    def test_builder_cut_off_by_a_limit_is_told(self):
        usual, until = self.on_claude, self.time + 600
        self.on_claude = lambda call: limit(until) if call["n"] == 1 else usual(call)
        self.assertEqual(self.loop(), 0)
        self.assertNotIn("cut off", self.prompts()[0])
        self.assertIn("cut off", self.prompts()[1])

    def test_stopped_before_a_commit_without_changes_and_cleaned(self):
        self.on_critic = lambda call: verdict(("high", "x")) if call["n"] == 1 else verdict(earlier=[("crit-1", "withdrawn")])
        usual = self.on_claude
        self.on_claude = lambda call: usual(call) if call["n"] == 1 else claude()
        self.on_run_tests = lambda call: None
        self.killed("on_run_tests", when=lambda call: call["n"] == 2, after=True)
        state = en.load_state(self.p)
        st = state["items"]["openspec/one"]
        self.g("worktree", "remove", "--force", st["worktree"])
        st.update(ready=False, step="commit", in_flight=None)
        en.save_state(self.p, state)
        self.assertEqual(self.loop(), 0)


    def test_revised_task_is_not_a_new_one(self):
        self.configure(approval={"plan": "ask"})
        self.loop()
        self.ask("reject", why="name it better")

        def revise(call):
            self.put(PLAN, TASKS.replace("write a", "write better"), call["cwd"])
            return claude()

        self.on_claude = revise
        self.loop()
        self.on_claude = lambda call: LoopCase.on_claude(self, call)
        self.ask("approve")
        self.assertEqual(self.loop(), 0)
        self.assertEqual(self.loop(), 0, self.e.message)
        self.done()

    def test_run_from_a_branch_of_the_loop(self):
        self.change("three", TASKS.replace("write a", "write c"))
        self.save("three")
        self.configure(roadmap={"depends_on": {"three": ["one"]}})
        self.assertEqual(self.loop(only={"openspec/one"}), 0)
        self.g("checkout", "-q", "autoloop/one")
        self.assertEqual(self.loop(), 3)
        self.assertIn("autoloop/one", self.e.message)
        self.assertIsNone(self.st()["merged"])
        self.g("checkout", "-q", "main")
        self.assertEqual(self.loop(), 0)
        self.assertIn("a = ", self.g("show", "autoloop/three:src/a.py"))

    def test_approved_plan_starts_from_the_base_of_today(self):
        self.change("two", TASKS.replace("write a", "write b"))
        self.save("two")
        self.configure(approval={"plan": "ask"}, limits={"max_open_items": 1})
        self.loop()
        self.ask("approve")
        self.ask("approve", item="two")
        self.assertEqual(self.loop(), 3)
        self.g("merge", "-q", "autoloop/one")
        self.assertEqual(self.loop(), 0)
        self.g("merge-base", "--is-ancestor", "main", "autoloop/two")
        self.assertEqual(self.messages("autoloop/two"), ["Change two - 1. First", "Change two - finish"])

    def test_retry_without_a_commit_starts_from_the_base_of_today(self):
        """Also with a worktree that is still there; a builder's unsaved work is never moved."""
        for dirty in (False, True):
            with self.subTest(dirty=dirty):
                self.setUp()
                self.configure(rounds={"max": 1}, workspace={"setup": ["install"], "remove": "never"})
                self.on_install = lambda call: self.put("deps/x", "x\n", call["cwd"])
                self.on_claude = lambda call, dirty=dirty: (self.put("src/half.py", "h\n", call["cwd"]) if dirty else None) or claude()
                self.assertEqual(self.loop(), 3)
                self.put("src/new.py", "new\n")
                self.save("the base moves")
                self.on_claude = lambda call: LoopCase.on_claude(self, call)
                self.ask("retry")
                self.assertEqual(self.loop(), 0)
                files = self.g("ls-tree", "-r", "--name-only", "autoloop/one").splitlines()
                self.assertEqual(("src/new.py" in files, "src/half.py" in files, "deps/x" in files), (not dirty, dirty, False))

    def test_retry_after_a_long_wait_in_a_fix_goes_on_with_the_fix(self):
        self.configure(limits={"max_wait_hours": 0.01})
        self.on_critic = lambda call: verdict(("high", "x")) if call["n"] == 1 else verdict(earlier=[("crit-1", "resolved")])
        usual = self.on_claude

        def hook(call):
            if "Phase: fix" not in call["prompt"] or self.ready:
                return usual(call)
            self.put("src/half.py", "half\n", call["cwd"])
            ev = [{"type": "system", "subtype": "api_retry", "error_status": 529, "error": "overloaded"}, {"type": "result", "is_error": True, "subtype": "x"}]
            return result(1, "\n".join(json.dumps(e) for e in ev))

        self.ready, self.on_claude = False, hook
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "waited_too_long")
        self.ready = True
        self.ask("retry")
        self.assertEqual(self.loop(), 0)
        self.assertIn("cut off", self.prompts()[-1])
        self.assertEqual(self.g("show", "autoloop/one:src/half.py"), "half")


class Checklist(Hands):
    CHANGES = {}
    TODO = "## A\n- [ ] write a\n- [ ] add tests\n## B\n- [ ] write b\n- [ ] add tests\n"

    def setUp(self):
        super().setUp()
        self.put("TODO.md", self.TODO)
        self.save("todo")
        self.configure(plans=[{"type": "checklist", "file": "TODO.md"}])
        self.on_claude = self.build

    def build(self, call):
        f = call["cwd"] / "TODO.md"
        name = re.search(r"of '(\w)'", call["prompt"]).group(1)
        head, _, rest = f.read_text(encoding="utf-8").partition(f"## {name}\n")
        own, sep, after = rest.partition("## ")
        for line in call["prompt"].splitlines():
            if line.startswith("- [ ] "):
                own = own.replace(line, line.replace("[ ]", "[x]"))
                self.put(f"src/{name}-{line.split()[-1]}.py", f"{call['n']}\n", call["cwd"])
        f.write_text(f"{head}## {name}\n{own}{sep}{after}", encoding="utf-8", newline="\n")
        return claude()

    def todo(self, name) -> dict:
        return en.load_state(self.p)["items"][f"checklist/{name}"]

    def test_tick_belongs_to_its_own_heading(self):
        self.configure(rounds={"max": 1})
        self.on_run_tests = lambda call: result(1, "red") if call["n"] == 2 else None
        self.assertEqual(self.loop(), 3)
        self.assertEqual((self.todo("a")["status"], self.todo("b")["status"]), ("done", "parked"))
        self.put("TODO.md", self.TODO.replace("write b", "write better"))
        self.save("corrected")
        self.ask("retry", item="b")
        self.assertEqual(self.loop(), 0)
        self.assertIn("- [ ] add tests", self.prompts()[-1])

    def test_new_task_under_a_finished_heading(self):
        self.assertEqual(self.loop(), 0)
        self.g("merge", "-q", "autoloop/b")
        self.put("TODO.md", (self.p / "TODO.md").read_text(encoding="utf-8").replace("## B", "- [ ] write more\n## B"))
        self.save("more")
        self.assertEqual(self.loop(), 0)
        self.assertIn("write more", self.prompts()[-1])
        self.assertEqual(self.todo("a")["branch"], "autoloop/a-2")
        self.assertEqual(len(self.prompts()), 3, "b had nothing new")
        self.g("merge", "-q", "autoloop/a-2")
        self.assertEqual(self.loop(), 0)
        self.assertEqual(len(self.prompts()), 3)

    def test_new_task_before_the_merge_is_mentioned(self):
        self.assertEqual(self.loop(), 0)
        self.put("TODO.md", self.TODO.replace("## B", "- [ ] write more\n## B"))
        self.save("more")
        self.assertEqual(self.loop(), 3)
        self.assertIn("checklist/a", self.e.message)
        self.assertIn("autoloop/a", self.e.message)
        self.assertEqual(len(self.prompts()), 2)

    def test_new_task_under_a_heading_that_was_skipped(self):
        self.put("TODO.md", "## A\n- [x] write a\n")
        self.save("done")
        self.assertEqual(self.loop(), 0)
        self.assertEqual(self.calls, [])
        self.put("TODO.md", "## A\n- [x] write a\n- [ ] write more\n")
        self.save("more")
        self.assertEqual(self.loop(), 0)
        self.assertIn("write more", self.prompts()[0])

    def test_source_taken_off_the_list(self):
        self.configure(rounds={"max": 1})
        self.on_run_tests = lambda call: result(1, "red")
        self.loop()
        self.change("one", TASKS)
        self.save("one")
        self.configure(plans=[{"type": "openspec"}])
        self.on_claude = lambda call: LoopCase.on_claude(self, call)
        self.ask("retry", item="a")
        before = len(self.calls)
        self.loop()
        self.assertEqual({c["cwd"].name for c in self.calls[before:]}, {"one"})


class Sources(Hands):
    def test_source_added_while_an_item_is_open(self):
        self.configure(rounds={"max": 1})
        self.on_run_tests = lambda call: result(1, "red") if call["n"] == 1 else None
        self.loop()
        self.put("TODO.md", "- [x] done before\n")
        self.save("todo")
        self.configure(plans=[{"type": "openspec"}, {"type": "checklist", "file": "TODO.md"}])
        self.ask("retry")
        self.assertEqual(self.loop(), 0)

    def test_unreadable_file_parks_only_its_item(self):
        self.change("two", TASKS)
        self.save("two")
        for n, exc in enumerate((SystemExit("no such file"), UnicodeDecodeError("utf-8", b"x", 0, 1, "bad"))):
            with self.subTest(exc=exc):
                if n:
                    self.setUp()
                    self.change("two", TASKS)
                    self.save("two")

                def hook(call, exc=exc):
                    if call["cwd"].name == "one":
                        raise exc

                self.on_run_tests = hook
                self.assertEqual(self.loop(), 3)
                self.assertEqual(self.st()["reason"], "error")
                self.done("two")


class Config(Hands):
    CHANGES = {"one": TASKS, "two": TASKS}

    def test_corrected_final_command(self):
        self.configure(frameworks={"openspec": {"finalize": "archvie {name}"}})
        self.on_archvie = lambda call: result(127, "", "not found")
        only = {"openspec/one"}
        self.assertEqual(self.loop(only=only), 3)
        self.assertEqual(self.st()["reason"], "finalize_failed")
        self.configure(frameworks={"openspec": {"finalize": "archive {name}"}})
        self.ask("retry")
        self.assertEqual(self.loop(only=only), 0)

    def test_narrowed_list(self):
        self.configure(rounds={"max": 1})
        self.on_run_tests = lambda call: result(1, "x") if call["n"] < 3 else None
        self.loop(only={"openspec/one"})
        self.configure(plans=[{"type": "openspec", "include": ["one"]}])
        self.ask("retry")
        self.loop()
        self.assertIsNone(self.st("two")["branch"])
        self.assertEqual({c["cwd"].name for c in self.calls if c["name"] == "claude"}, {"one"})
        self.configure(plans=[{"type": "openspec", "include": ["two"]}])
        self.ask("retry") if self.st()["status"] == "parked" else None
        before = len(self.calls)
        self.loop()
        self.assertNotIn("one", {c["cwd"].name for c in self.calls[before:]}, "also when it was started before")

    def test_deleted_plan_is_not_built(self):
        self.loop(only={"openspec/one"})
        self.g("rm", "-rq", "openspec/changes/two")
        self.g("commit", "-qm", "not wanted")
        self.assertEqual(self.loop(), 0)
        self.assertEqual({c["cwd"].name for c in self.calls}, {"one", "proj"} & {c["cwd"].name for c in self.calls})


class Checks(Hands):
    def test_validator_that_changes_code_after_another_one(self):
        self.configure(validators=[{"name": "tests", "run": "run-tests"}, {"name": "fmt", "run": "fmt"}])
        self.on_fmt = lambda call: self.put("src/a.py", "FORMATTED\n", call["cwd"])
        self.on_run_tests = lambda call: result(1, "bad format") if (call["cwd"] / "src/a.py").read_text() == "FORMATTED\n" else None
        self.assertEqual(self.loop(), 3)
        self.assertIn("bad format", self.st()["message"])

    def test_final_validators_run_without_final_commands(self):
        self.configure(frameworks={"openspec": {"finalize": None}},
                       validators=[{"name": "last", "run": "last", "at": "finalize"}])
        self.on_last = lambda call: result(1, "never good")
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "finalize_failed")
        self.assertIn("never good", self.st()["message"])


class Plans(Hands):
    CHANGES = {"one": JUDGE}

    def test_closed_task_that_became_another_one(self):
        self.on_archive_was = self.on_archive
        self.on_archive = lambda call: result(1, "", "busy")
        self.loop()
        self.ask("close", task="1.2", why="fine")
        self.loop()
        self.assertEqual(self.st()["reason"], "finalize_failed")
        self.put(PLAN, JUDGE.replace("judge the water", "approve the costs"))
        self.save("another question")
        self.on_archive = self.on_archive_was
        self.ask("retry")
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "person_task")
        self.assertIn("approve the costs", self.inbox("person_task")[0]["text"])

    def test_rejection_of_a_task_that_became_another_one(self):
        self.loop()
        self.put(PLAN, JUDGE.replace("judge the water", "approve the costs"))
        self.save("another question")
        self.ask("reject", task="1.2", why="wrong colour")
        self.assertEqual(self.loop(), 3)
        self.assertNotIn("wrong colour", "".join(self.prompts()))
        self.assertIn("approve the costs", self.inbox("person_task")[0]["text"])

    def test_open_task_that_left_the_plan(self):
        self.loop()
        self.put(PLAN, TASKS)
        self.save("no question")
        self.by_hand({PLAN: "## 1. First\n- [x] 1.1 write a\n"})
        self.ask("close", task="1.2", why="gone")
        self.assertEqual(self.loop(), 0)
        self.assertEqual(self.inbox("person_task"), [])

    def test_approve_only_what_asks_for_approval(self):
        self.put(PLAN, "- [ ] 1.1 [loop:nope] x\n- [ ] 1.2 write a\n")
        self.save("wrong name")
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "plan_problem")
        with self.assertRaisesRegex(ValueError, "does not wait for approval"):
            self.ask("approve")

    def test_file_added_while_bringing_two_plans_together(self):
        self.configure(approval={"plan": "ask"})
        self.loop()
        self.ask("reject", why="x")
        self.on_claude = lambda call: self.put("openspec/changes/one/proposal.md", "# Theirs\n", call["cwd"]) or claude()
        self.loop()
        self.put("openspec/changes/one/proposal.md", "# Mine\n")
        self.save("mine")
        self.ask("retry")
        self.loop()
        self.assertEqual(self.st()["reason"], "two_plans")
        self.by_hand({"openspec/changes/one/proposal.md": "# Both\n", "openspec/changes/one/specs/cap/spec.md": "# New spec\n"})
        self.ask("retry")
        self.loop()
        self.assertIn("openspec/changes/one/specs/cap/spec.md", self.st()["item"]["context_files"])


class Prepared(Hands):
    CHANGES = {"one": None}

    def test_solved_problem_and_ignored_file_while_preparing(self):
        (self.p / ".gitignore").write_text(".autoloop/\ncache/\nhidden/\n", newline="\n")
        self.save("ignore")

        def hook(call):
            if call["n"] == 1:
                self.put("openspec/changes/one/hidden/x.md", "x\n", call["cwd"])
                self.put(PLAN, TASKS, call["cwd"])
                with open(call["argv"][call["argv"].index("--settings") + 1].replace("settings.json", "writes"), "w") as fh:
                    fh.write(f"{call['cwd'] / 'openspec/changes/one/hidden/x.md'}\n")
            elif call["n"] == 2:
                (call["cwd"] / "openspec/changes/one/hidden/x.md").unlink(missing_ok=True)
                self.put(PLAN, TASKS, call["cwd"])
            else:
                self.work(call)
            return claude()

        self.on_claude = hook
        self.assertEqual(self.loop(), 0)
        self.assertIn("hidden/x.md", self.prompts()[1])
        self.assertNotIn("hidden/x.md", self.prompts()[2])


    def test_unsaved_list_keeps_the_worktree(self):
        self.on_claude = lambda call: self.put(PLAN, "- [ ] 1.1 [loop:nope] x\n", call["cwd"]) or claude()
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "prepare_failed")
        self.assertTrue((Path(self.st()["worktree"]) / PLAN).exists())


class Answers(Hands):
    def test_answer_reaches_a_round_that_works(self):
        qid = lc.Inbox(self.p).add("question", "openspec/one", "build", "Which API?", "v1")
        lc.Inbox(self.p).answer(qid, "use v2")
        usual = self.on_claude
        self.on_claude = lambda call: result(1, "", "crashed at once") if call["n"] == 1 else usual(call)
        self.assertEqual(self.loop(), 0)
        self.assertIn("use v2", self.prompts()[1])
        self.assertEqual(lc.Inbox(self.p).pending_answers(), [])

    def test_answer_twice(self):
        box = lc.Inbox(self.p)
        qid = box.add("question", "openspec/one", "build", "Which API?", "v1")
        box.answer(qid, "v2")
        box.answer(qid, "v3")  # not read yet, so it may still change
        box.consume([qid])
        with self.assertRaisesRegex(SystemExit, "consumed"):
            box.answer(qid, "v4")

    def test_entry_that_was_closed_is_made_again(self):
        box = lc.Inbox(self.p)
        first = box.once("k", "permission", "openspec/one", "build", "may I?")
        self.assertEqual(box.once("k", "permission", "openspec/one", "build", "may I?"), first)
        box.close(first, "started over")
        second = box.once("k", "permission", "openspec/one", "build", "may I?")
        self.assertNotEqual(first, second)
        box.answer(second, "no")
        self.assertEqual(box.once("k", "permission", "openspec/one", "build", "may I?"), second, "it was answered")

    def test_stuck_advisor_when_sessions_fail(self):
        self.configure(advisors=[{"name": "arch", "provider": "acme", "command": ["adviser"], "when": ["stuck"]}], rounds={"max": 9, "stall_after": 2})
        self.on_adviser = lambda call: "try smaller steps"
        self.on_claude = lambda call: claude(subtype="error_max_turns", is_error=True)
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.names().count("adviser"), 1)
        self.assertTrue(any("try smaller steps" in p for p in self.prompts()))


class Merging(Hands):
    def setUp(self):
        super().setUp()
        self.remote, self.other = self.top / "remote.git", self.top / "other"
        self.g("clone", "-q", "--bare", ".", str(self.remote))
        self.g("remote", "add", "origin", str(self.remote))
        self.g("fetch", "-q", "origin")
        self.g("clone", "-q", "-c", f"core.autocrlf={AUTOCRLF}", str(self.remote), str(self.other))
        for k, v in (("user.name", "o"), ("user.email", "o@example.org")):
            self.g("config", k, v, cwd=self.other)
        self.configure(workspace={"base": "origin/main"}, integrate={"refresh": "fetch", "commands": ["ship {branch}"]})
        self.on_fetch = lambda call: self.g("fetch", "-q", "origin", cwd=call["cwd"]) and None
        self.on_ship = self.ship

    def ship(self, call, undo=False):
        self.g("pull", "-q", cwd=self.other)
        self.g("fetch", "-q", str(self.p), call["argv"][1], cwd=self.other)
        self.g("merge", "-q", "--no-ff", "--no-edit", "FETCH_HEAD", cwd=self.other)
        if undo:
            self.g("revert", "--no-edit", "-m", "1", "HEAD", cwd=self.other)
        self.g("push", "-q", cwd=self.other)

    def test_two_items_that_note_their_assumptions(self):
        self.put(PLAN, JUDGE)
        self.change("two", TASKS.replace("write a", "write b"))
        self.save("two")
        self.g("push", "-q", "origin", "main")
        self.g("fetch", "-q")
        usual = self.on_claude

        def hook(call):
            path = re.search(r"as one line in (\S+?)\.\n", self.rules(call)).group(1)
            old = (call["cwd"] / path).read_text(encoding="utf-8") if (call["cwd"] / path).exists() else ""
            self.put(path, old + f"assumed {call['cwd'].name}\n", call["cwd"])
            return usual(call)

        self.on_claude = hook
        self.loop()
        self.done("two")
        self.ask("close", task="1.2", why="fine")
        self.assertEqual(self.loop(), 0)

    def rules(self, call) -> str:
        return Path(call["argv"][call["argv"].index("--settings") + 1].replace("settings.json", "rules.md")).read_text(encoding="utf-8")

    def test_answer_while_waiting_for_the_remote(self):
        usual = self.on_fetch
        box = lc.Inbox(self.p)

        def fetch(call):
            if call["n"] == 1:
                box.answer(box.add("question", "openspec/one", "build", "Which API?", "v1"), "use v2")
            return usual(call)

        self.on_fetch = fetch
        self.assertEqual(self.loop(), 0)
        self.assertIn("use v2", self.prompts()[1])

    def test_merge_commit_that_was_reverted(self):
        self.on_ship = lambda call: self.ship(call, undo=True)
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "merge_undone")

    def test_merge_commit_with_later_work_on_the_base(self):
        def ship(call):
            self.ship(call)
            self.put("src/later.py", "x\n", self.other)
            self.save("later", self.other)
            self.g("push", "-q", cwd=self.other)

        self.on_ship = ship
        self.assertEqual(self.loop(), 0)

    def test_critics_do_not_get_the_base_that_a_person_merged(self):
        usual = self.on_critic

        def critic(call):
            if call["n"] == 1:
                self.g("pull", "-q", cwd=self.other)
                self.put("src/a.py", "theirs\n", self.other)
                self.put("src/foreign.py", "FOREIGN\n", self.other)
                self.save("theirs", self.other)
                self.g("push", "-q", cwd=self.other)
            return usual(call)

        self.on_critic = critic
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "conflict")
        self.by_hand({"src/a.py": "both\n"}, merge="origin/main")
        self.ask("retry")
        self.assertEqual(self.loop(), 0)
        self.assertIn("+both", self.prompts("critic")[-1])
        self.assertNotIn("FOREIGN", "".join(self.prompts("critic")))


class Limits(Hands):
    CHANGES = {"one": TASKS, "two": TASKS}

    def test_limit_for_one_model_leaves_the_other_models_free(self):
        self.configure(builder={"provider": "anthropic", "command": ["claude", "--model", "sonnet"]},
                       critics=[{"name": "crit", "provider": "anthropic", "focus": "x", "command": ["critic", "--model", "opus"]}])
        until = self.time + 900
        built = []
        usual = self.on_claude
        self.on_claude = lambda call: built.append((call["cwd"].name, self.time)) or usual(call)
        self.on_critic = lambda call: limit(until, "seven_day_opus") if self.time < until else verdict()
        self.assertEqual(self.loop(), 0)
        self.assertEqual([n for n, at in built if at < until], ["one", "two"])

    def test_lock_of_a_process_that_was_killed(self):
        code = ("import sys, time; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import loopcore as lc; "
                "lock = lc.RunLock(Path(sys.argv[2])); print(lock.acquire(), flush=True); time.sleep(60)")
        child = subprocess.Popen([sys.executable, "-c", code, str(Path(lc.__file__).parent), str(self.p)], stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(child.stdout.readline().strip(), "True")
            lock = lc.RunLock(self.p)
            self.assertFalse(lock.acquire())
        finally:
            child.kill()
            child.wait()
            child.stdout.close()
        for _ in range(50):  # Windows lets go of the lock a moment later
            if lock.acquire():
                break
            time.sleep(0.1)
        self.assertIsNotNone(lock.fh)
        lock.release()


if __name__ == "__main__":
    unittest.main(verbosity=2)
