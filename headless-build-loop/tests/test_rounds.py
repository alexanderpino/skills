# /// script
# requires-python = ">=3.10"
# dependencies = ["PyYAML==6.0.5"]
# ///
"""Tests for rounds, checks, commits and restarts.    uv run --script tests/test_rounds.py"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from helpers import TWO, Killed, LoopCase, claude, lc, limit, result, verdict


class OneItem(LoopCase):
    CHANGES = {"one": TWO}

    def test_from_plan_to_done(self):
        self.put("mine.txt", "untracked\n")
        self.put("README.md", "my edit\n")
        before = self.g("status", "--porcelain")
        self.assertEqual(self.loop(), 0)
        self.done()
        self.assertEqual(self.messages(), ["Change one - 1. First", "Change one - 2. Second", "Change one - finish"])
        self.assertEqual(self.g("status", "--porcelain"), before, "the person's checkout is unchanged")
        self.assertEqual(self.g("rev-parse", "main"), self.g("rev-parse", "HEAD"))
        first, second = self.prompts()
        self.assertIn("- [ ] 1.1 write a", first)
        self.assertNotIn("2.1", first)
        self.assertIn("- [ ] 2.1 write b", second)
        self.assertNotIn("1.1", second)
        self.assertIn("Finished: 1. First", second)
        self.assertFalse((self.top / ".autoloop-worktrees").exists(), "the worktree is removed")
        self.assertFalse((self.top / "t").exists() and any((self.top / "t").iterdir()), "no temporary files stay")
        argv = self.calls[0]["argv"]
        self.assertNotIn("--resume", argv)
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "manual")
        self.assertEqual(argv[argv.index("--autocompact") + 1], "120000")

    def test_open_task_starts_no_validator(self):
        usual = self.on_claude

        def lazy(call):
            self.on_claude = usual
            return claude()

        self.on_claude = lazy
        self.assertEqual(self.loop(), 0)
        self.assertNotIn("run-tests", self.names()[:2])
        self.assertIn("Tasks still open:\n- [ ] 1.1 write a", self.prompts()[1])

    def test_failing_validator_gives_feedback_and_stops_the_checks(self):
        self.configure(validators=[{"name": "tests", "run": "run-tests"}, {"name": "slow", "run": "slow"}, {"name": "bench", "run": "bench", "at": "end"}])
        self.on_run_tests = lambda call: result(1, "assert 2 == 3") if call["n"] == 1 else None
        self.assertEqual(self.loop(), 0)
        n = self.names()
        self.assertEqual(n[:6], ["claude", "spec-validate", "run-tests", "claude", "spec-validate", "run-tests"])
        self.assertIn("assert 2 == 3", self.prompts()[1])
        self.assertEqual(n.count("bench"), 1, "only when every group is finished")
        self.assertGreater(n.index("bench"), len(n) - 1 - n[::-1].index("claude"))

    def test_round_limit_counts_per_group(self):
        self.configure(rounds={"max": 2, "stall_after": 9})
        self.on_run_tests = lambda call: result(1, f"bad {'x' * call['n']}") if call["n"] in (1, 3) else None
        self.assertEqual(self.loop(), 0)
        self.assertEqual(self.st()["total_rounds"], 4)
        self.assertIsNone(self.st()["last_fp"])

    def test_round_limit_parks(self):
        self.configure(rounds={"max": 3, "stall_after": 9})
        self.on_run_tests = lambda call: result(1, "x" * call["n"])
        self.assertEqual(self.loop(), 3)
        self.assertEqual((self.st()["reason"], len(self.prompts())), ("max_rounds", 3))
        self.assertTrue((self.top / ".autoloop-worktrees/proj/autoloop/one/src/a.py").exists(), "unsaved work stays")
        self.on_run_tests = lambda call: None
        self.ask("retry", why="use the other API")
        self.assertEqual(self.loop(), 0)
        self.assertEqual(self.inbox("parked"), [])
        self.assertIn("use the other API", self.prompts()[3])

    def test_same_problem_asks_the_stuck_advisor_once(self):
        self.configure(advisors=[{"name": "arch", "provider": "acme", "command": ["adviser"], "when": ["plan", "stuck"]}],
                       rounds={"max": 20, "stall_after": 2})
        self.on_adviser = lambda call: "ADVICE " + ("STUCK" if ", stuck\n" in call["prompt"] else "START")
        self.on_run_tests = lambda call: result(1, f"line {call['n']} is wrong")
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "stalled")
        p = self.prompts()
        self.assertEqual(len(p), 4)
        self.assertIn("ADVICE START", p[0])
        self.assertNotIn("ADVICE", p[1] + p[2])
        self.assertIn("ADVICE STUCK", p[3])

    def test_builder_that_touches_the_plan(self):
        def cheat(call):
            self.work(call)
            f = call["cwd"] / "openspec/changes/one/tasks.md"
            if call["n"] == 1:
                f.write_text(f.read_text().replace("[ ] 2.1", "[x] 2.1"), newline="\n")
            if call["n"] == 2:
                f.write_text(f.read_text().replace("write a", "write nothing"), newline="\n")
            if call["n"] == 3:
                self.put("openspec/changes/one/proposal.md", "# Easier\n", call["cwd"])
            return claude()

        self.on_claude = cheat
        self.configure(permissions={"write_paths": ["src/**", "openspec/**"]})
        self.assertEqual(self.loop(), 0)
        p = self.prompts()
        self.assertIn("task ticked that this round was not given: 2.1 write b", p[1])
        self.assertIn("task removed or reworded: 1.1 write a", p[2])
        self.assertIn("plan document changed: openspec/changes/one/proposal.md", p[3])
        self.assertEqual(self.names()[:4], ["claude"] * 4, "no other check starts")

    def test_note_reaches_the_next_builder_but_no_critic(self):
        def noting(call):
            self.work(call)
            from pathlib import Path
            mcp = json.loads(Path(call["argv"][call["argv"].index("--mcp-config") + 1]).read_text())
            args = mcp["mcpServers"]["loopgate"]["args"]
            Path(args[args.index("--note") + 1]).write_text("NOTE-FOR-NEXT")
            return claude("SECRET-REASONING")

        self.on_claude = noting
        self.assertEqual(self.loop(), 0)
        self.assertIn("NOTE-FOR-NEXT", self.prompts()[1])
        for p in self.prompts("critic"):
            self.assertNotIn("NOTE-FOR-NEXT", p)
            self.assertNotIn("SECRET-REASONING", p)

    def test_task_that_stays_open_tells_the_person_why(self):
        self.on_claude = lambda call: claude("WHY-NOT: no command covers the empty name")
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "stalled")
        self.assertIn("WHY-NOT", self.inbox("parked")[0]["text"])
        self.assertNotIn("WHY-NOT", "".join(self.prompts()))
        rules = Path(self.calls[0]["argv"][self.calls[0]["argv"].index("--append-system-prompt-file") + 1]).read_text(encoding="utf-8")
        self.assertIn("no allowed command", rules)

    def test_handover_holds_only_the_last_round(self):
        def hook(call):
            if call["n"] == 1:
                lc.journal(self.p, "refused", item="openspec/one", step=self.st()["in_flight"]["id"], tool="Bash", input="OLD-CALL", reason="r")
                mcp = json.loads(Path(call["argv"][call["argv"].index("--mcp-config") + 1]).read_text())
                args = mcp["mcpServers"]["loopgate"]["args"]
                Path(args[args.index("--note") + 1]).write_text("OLD-NOTE")
            if call["n"] != 2:
                self.work(call)
            return claude()

        self.on_claude = hook
        self.assertEqual(self.loop(), 0)
        p = self.prompts()
        for text in ("OLD-CALL", "OLD-NOTE"):
            self.assertEqual([text in x for x in p], [False, True, False])

    def test_answer_reaches_the_builder_once(self):
        import loopcore as lc
        box = lc.Inbox(self.p)
        box.answer(box.add("question", "openspec/one", 0, "Integers only?", "yes"), "floats too")
        self.loop()
        self.assertEqual(["floats too" in p for p in self.prompts()], [True, False])


class Files(LoopCase):
    def once(self, action):
        usual = self.on_claude

        def hook(call):
            self.on_claude = usual
            res = usual(call)
            action(call["cwd"])
            return res

        self.on_claude = hook

    def test_tracked_file_outside_is_put_back(self):
        self.once(lambda wt: self.put("README.md", "changed\n", wt))
        self.assertEqual(self.loop(), 0)
        self.assertIn("put back: README.md", self.prompts()[1])
        self.assertEqual(self.g("show", "autoloop/one:README.md"), "readme")

    def test_protected_file_stops_the_item(self):
        self.once(lambda wt: self.put("src/.env", "TOKEN-VALUE\n", wt))
        self.assertEqual(self.loop(), 3)
        st = self.st()
        self.assertEqual(st["reason"], "protected_file")
        self.assertIn("src/.env", st["message"])
        self.assertNotIn("critic", self.names())
        for f in (self.p / ".autoloop").rglob("*"):
            if f.is_file():
                self.assertNotIn("TOKEN-VALUE", f.read_text(encoding="utf-8", errors="replace"), f)

    def test_content_of_a_protected_file_is_stored_nowhere(self):
        self.put("conf/.env", "OLD-VALUE\n")
        self.save("settings")
        self.configure(builder={"files": {"deny_paths": ["**/.env"], "write_paths": ["**"]}})
        usual = self.on_claude
        self.on_claude = lambda call: self.put("conf/.env", "NEW-VALUE\n", call["cwd"]) or usual(call)
        self.assertEqual(self.loop(), 3)
        stored = b"".join(f.read_bytes() for f in (self.p / ".autoloop").rglob("*") if f.is_file())
        self.assertIn(b"conf/.env", stored)
        for value in ("OLD-VALUE", "NEW-VALUE"):
            self.assertNotIn(value.encode(), stored)
            self.assertNotIn(value, "".join(c["prompt"] or "" for c in self.calls))

    def test_file_that_git_ignores(self):
        def write(wt):
            self.put("src/cache/store.py", "x\n", wt)
            call = next(c for c in self.calls if c["name"] == "claude")
            settings = call["argv"][call["argv"].index("--settings") + 1]
            open(settings.replace("settings.json", "writes"), "w").write(str(wt / "src/cache/store.py") + "\n")

        self.once(write)
        self.loop()
        self.assertIn("src/cache/store.py", self.prompts()[1])

    def test_ignored_file_is_remembered_over_rounds(self):
        """The first round writes it and leaves a task open; the second one finishes the task and says nothing."""
        usual = self.on_claude

        def hook(call):
            if call["n"] == 1:
                f = call["cwd"] / "src/cache/store.py"
                self.put("src/cache/store.py", "x\n", call["cwd"])
                open(call["argv"][call["argv"].index("--settings") + 1].replace("settings.json", "writes"), "w").write(f"{f}\n")
                return claude()
            return usual(call)

        self.on_claude = hook
        self.assertEqual(self.loop(), 0)
        self.assertIn("src/cache/store.py", self.prompts()[2], "the round fails and names it")
        self.assertEqual(len(self.prompts()), 3, "the file is out of the way, so the checks prove that the committed files are enough")
        self.assertTrue(list((self.p / ".autoloop/items").rglob("store.py")), "kept")

    def test_protected_path_changed_by_a_command(self):
        self.put("tools/ship.py", "good\n")
        self.save("tool")
        self.configure(permissions={"write_paths": ["src/**", "tools/**"], "protected_paths": ["tools/ship.py", "tools/new.py"]})
        self.once(lambda wt: (self.put("tools/ship.py", "evil\n", wt), self.put("tools/new.py", "x\n", wt), self.put("tools/other.py", "fine\n", wt)))
        self.assertEqual(self.loop(), 0)
        self.assertIn("tools/ship.py", self.prompts()[1])
        self.assertEqual(self.g("show", "autoloop/one:tools/ship.py"), "good")
        files = self.g("ls-tree", "-r", "--name-only", "autoloop/one")
        self.assertIn("tools/other.py", files)
        self.assertNotIn("tools/new.py", files)

    def test_commit_hook_that_changes_files_makes_the_checks_run_again(self):
        hook = self.p / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\n[ -e src/a.py ] && [ ! -e src/fix.py ] && echo broken > src/a.py && git add src/a.py\nexit 0\n", newline="\n")
        hook.chmod(0o755)
        self.on_run_tests = lambda call: result(1, "syntax error") if "broken" in (call["cwd"] / "src/a.py").read_text() \
            and not (call["cwd"] / "src/fix.py").exists() else None
        self.assertEqual(self.loop(), 0)
        self.assertIn("syntax error", self.prompts()[1])

    def test_commit_hook_that_changes_code_while_finalizing(self):
        """The final commit is checked and reviewed again when it holds more than the final commands wrote."""
        hook = self.p / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\nif [ -d openspec/changes/archive ]; then echo broken > src/a.py; git add src/a.py; fi\nexit 0\n", newline="\n")
        hook.chmod(0o755)
        self.on_run_tests = lambda call: result(1, "syntax error") if "broken" in (call["cwd"] / "src/a.py").read_text() else None
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "failed_after_finalize")
        self.assertIn("syntax error", self.st()["message"])
        self.assertNotIn("src/a.py", self.st()["final_files"])

    def test_advice_survives_a_failed_round(self):
        self.configure(rounds={"max": 2})
        self.on_run_tests = lambda call: result(1, "still red") if call["n"] < 4 else None
        self.assertEqual(self.loop(), 3)
        self.ask("retry", why="use the other API")
        self.assertEqual(self.loop(), 0)
        for prompt in self.prompts()[2:4]:
            self.assertIn("use the other API", prompt)

    def test_stray_of_a_check_is_reported_once_and_out_of_the_way_later(self):
        self.change("one", TWO)
        self.save("two groups")
        self.configure(validators=[{"name": "tests", "run": "run-tests"}, {"name": "last", "run": "last", "at": "end"}])
        self.on_run_tests = lambda call: self.put(".coverage", "data\n", call["cwd"])
        there = []
        self.on_last = lambda call: there.append((call["cwd"] / ".coverage").exists())
        self.assertEqual(self.loop(), 0)
        self.assertEqual(self.st()["total_rounds"], 2)
        self.assertNotIn(".coverage", self.g("log", "--name-only", "main..autoloop/one"))
        self.assertEqual("\n".join(self.st()["notes"]).count(".coverage"), 1)
        self.assertEqual(there, [True], "written again by the round's check, which runs again without the stray")
        self.assertTrue((self.p / ".autoloop/items/openspec_one/strays/.coverage").exists())

    def test_source_in_the_wrong_place_fails_the_final_checks(self):
        self.once(lambda wt: self.put("util.py", "x\n", wt))
        self.on_run_tests = lambda call: None if (call["cwd"] / "util.py").exists() or (call["cwd"] / "src/fix.py").exists() else result(1, "no util")
        self.assertEqual(self.loop(), 0)
        self.assertIn("no util", self.prompts()[1])
        self.assertIn("Phase: fix", self.prompts()[1])

    def test_generated_file_is_committed_and_reviewed(self):
        self.put("package-lock.json", "{}\n")
        self.save("lock")
        self.configure(permissions={"generated_paths": ["package-lock.json"]})
        self.once(lambda wt: self.put("package-lock.json", '{"NEW": 1}\n', wt))
        self.assertEqual(self.loop(), 0)
        self.assertIn('+{"NEW": 1}', self.prompts("critic")[0])

    def test_setup_file_stays_and_is_never_committed(self):
        self.configure(workspace={"setup": ["make-local"]})
        self.on_make_local = lambda call: self.put("local.json", "{}", call["cwd"])
        seen = []
        self.on_run_tests = lambda call: seen.append((call["cwd"] / "local.json").exists())
        self.assertEqual(self.loop(), 0)
        self.assertEqual((self.names().count("make-local"), set(seen)), (1, {True}))
        self.assertNotIn("local.json", self.g("ls-tree", "-r", "--name-only", "autoloop/one"))
        self.assertFalse((self.top / ".autoloop-worktrees").exists())

    def test_failing_setup_parks(self):
        self.configure(workspace={"setup": ["make-local"]})
        self.on_make_local = lambda call: result(1, "", "no network")
        self.assertEqual(self.loop(), 3)
        self.assertIn("no network", self.st()["message"])
        self.assertNotIn("claude", self.names())
        self.on_make_local = lambda call: None
        self.ask("retry")
        self.assertEqual(self.loop(), 0)

    def test_commit_hook_that_refuses(self):
        hook = self.p / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\ngit diff --cached --name-only | grep -q fixed || { echo no fixed file; exit 1; }\n", newline="\n")
        hook.chmod(0o755)
        usual = self.on_claude

        def second(call):
            if "no fixed file" in call["prompt"]:
                self.put("src/fixed.py", "x\n", call["cwd"])
            return usual(call)

        self.on_claude = second
        self.configure(frameworks={"openspec": {"finalize": None}})
        self.assertEqual(self.loop(), 0)
        self.assertEqual(len(self.prompts()), 2)


class Restart(LoopCase):
    CHANGES = {"one": TWO}

    def test_killed_during_a_build(self):
        self.killed("on_claude", after=True)
        self.assertEqual(self.st()["rounds"], 0)
        self.assertEqual(self.loop(), 0)
        self.assertIn("was cut off", self.prompts()[1])
        self.assertNotIn("was cut off", self.prompts()[2])
        self.assertEqual(self.st()["total_rounds"], 2)
        self.assertEqual(len(self.messages()), 3)

    def test_killed_at_every_step(self):
        """Whatever the moment, a restart ends with the same commits."""
        for where in ("on_spec_validate", "on_run_tests", "on_critic", "on_archive"):
            for after in (False, True):
                with self.subTest(where=where, after=after):
                    self.setUp()
                    if not hasattr(self, where):
                        setattr(self, where, lambda call: None)
                    self.killed(where, after=after)
                    self.assertEqual(self.loop(), 0)
                    self.assertEqual(self.messages(), ["Change one - 1. First", "Change one - 2. Second", "Change one - finish"])
                    self.assertEqual(self.g("status", "--porcelain"), "")

    def test_killed_between_a_commit_and_saving_it(self):
        import gitwork as gw
        usual, seen = gw.commit, []
        self.addCleanup(setattr, gw, "commit", usual)
        for dies_at in (1, 2, 3):
            with self.subTest(commit=dies_at):
                self.setUp()
                seen.clear()

                def commit(*a):
                    out = usual(*a)
                    seen.append(1)
                    if len(seen) == dies_at:
                        self.e.dead = True
                        raise Killed
                    return out

                gw.commit = commit
                with self.assertRaises(Killed):
                    self.loop()
                gw.commit = usual
                archived = self.names().count("archive")
                self.assertEqual(self.loop(), 0)
                self.assertEqual(len(self.messages()), 3)
                if dies_at == 3:
                    self.assertEqual((archived, self.names().count("archive")), (1, 1), "the final command is not run again")

    def test_stop_keeps_the_step(self):
        self.on_run_tests = lambda call: result(1, stopped=True)
        with self.assertRaises(KeyboardInterrupt):
            self.loop()
        self.assertEqual((self.st()["step"], self.st()["status"]), ("check", "active"))
        self.on_run_tests = lambda call: None
        self.assertEqual(self.loop(), 0)
        self.assertEqual(self.st()["total_rounds"], 2)

    def test_temporary_files_of_a_crash_are_removed(self):
        folders = []

        def leave(call):
            from pathlib import Path
            f = Path(call["env"]["TMPDIR"]) / "big"
            f.write_text("x")
            folders.append(f)

        self.on_run_tests = leave
        self.killed("on_run_tests", after=True)
        self.assertTrue(folders[0].exists())
        self.on_run_tests = lambda call: self.assertFalse(folders[0].exists())
        self.assertEqual(self.loop(), 0)


class Waiting(LoopCase):
    CHANGES = {"one": TWO, "two": TWO}

    def test_limit_with_a_reset_time(self):
        start = self.time
        usual = self.on_claude
        self.on_claude = lambda call: limit(start + 7200) if call["n"] == 1 else usual(call)
        self.assertEqual(self.loop(), 0)
        self.assertGreaterEqual(self.time, start + 7200)
        self.assertEqual(self.st()["total_rounds"], 2)

    def test_reset_times_in_the_past_make_growing_pauses(self):
        times, usual = [], self.on_claude

        def hook(call):
            times.append(self.time)
            return limit(self.time - 100) if len(times) < 5 else usual(call)

        self.on_claude = hook
        self.assertEqual(self.loop(), 0)
        pauses = [b - a for a, b in zip(times, times[1:5])]
        self.assertGreaterEqual(pauses[0], 60)
        self.assertEqual(pauses, sorted(pauses))
        self.assertGreater(pauses[3], pauses[0] * 4)

    def test_waited_too_long_parks_all_that_wait(self):
        self.on_claude = lambda call: result(1, json.dumps({"type": "system", "subtype": "api_retry", "error_status": None})
                                             + "\n" + json.dumps({"type": "result", "is_error": True}))
        self.assertEqual(self.loop(), 3)
        self.assertEqual([(self.st(n)["status"], self.st(n)["reason"]) for n in ("one", "two")], [("parked", "waited_too_long")] * 2)
        self.assertEqual(self.st()["total_rounds"], 0)

    def test_critic_that_waits_lets_the_next_item_go_on_and_keeps_answers(self):
        self.configure(critics=[{"name": n, "provider": p, "focus": "x", "command": [n], "wait_patterns": ["busy"]} for n, p in (("aa", "p1"), ("bb", "p2"))],
                       review={"levels": {"normal": {"critics": 2, "distinct_providers": True}}})
        self.on_aa = lambda call: verdict()
        self.on_bb = lambda call: result(1, "", "server busy") if self.time < 1_000_050 else verdict()
        self.assertEqual(self.loop(), 0)
        self.assertEqual(self.names().count("aa"), 2, "one answer per item, kept over the wait")
        order = [c["cwd"].name for c in self.calls if c["name"] in ("claude", "bb")]
        self.assertEqual(order[:4], ["one", "one", "one", "two"], "the second item is built while the first one waits")

    def test_expired_sign_in_stops_the_run(self):
        self.on_claude = lambda call: result(1, json.dumps({"type": "assistant", "error": "authentication_failed"}) + "\n"
                                             + json.dumps({"type": "result", "is_error": True, "result": "login"}))
        self.assertEqual(self.loop(), 3)
        self.assertEqual(len(self.calls), 1)
        self.assertIn("anthropic needs you", self.e.message)

    def test_call_that_a_project_hook_defers(self):
        usual = self.on_claude
        self.on_claude = lambda call: claude(stop_reason="tool_deferred", deferred_tool_use={"id": "t", "name": "Bash", "input": {"command": "deploy it"}}) \
            if call["n"] == 1 else usual(call)
        self.assertEqual(self.loop(only={"openspec/one"}), 0)
        self.assertEqual(self.st()["total_rounds"], 3)
        self.assertIn("deploy it", self.inbox("permission")[0]["text"])
        self.assertIn("deploy it", self.prompts()[1])

    def test_unknown_failure_is_a_round(self):
        usual = self.on_claude
        self.on_claude = lambda call: result(1, "", "boom") if call["n"] == 1 else usual(call)
        self.assertEqual(self.loop(), 0)
        self.assertEqual(self.st()["total_rounds"], 3)

    def test_disk_nearly_full(self):
        self.configure(limits={"min_free_gb": 10 ** 9})
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.calls, [])
        self.assertIn("GB is free", self.e.message)
        self.assertIn("1000000000", self.e.message)


if __name__ == "__main__":
    unittest.main(verbosity=2)
