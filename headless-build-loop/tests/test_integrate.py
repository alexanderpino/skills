# /// script
# requires-python = ">=3.10"
# dependencies = ["PyYAML==6.0.5"]
# ///
"""Tests for `integrate`, a moved base and cleaning up.    uv run --script tests/test_integrate.py"""
from __future__ import annotations

import subprocess
import unittest
from pathlib import Path

from helpers import AUTOCRLF, TASKS, Killed, LoopCase, en, gw, result


class Integrating(LoopCase):
    """A bare repository beside the project is the remote; `ship` squash-merges into its main."""

    def setUp(self):
        super().setUp()
        self.remote = self.top / "remote.git"
        self.g("clone", "-q", "--bare", ".", str(self.remote))
        self.g("remote", "add", "origin", str(self.remote))
        self.g("fetch", "-q", "origin")
        self.other = self.top / "other"
        self.g("clone", "-q", "-c", f"core.autocrlf={AUTOCRLF}", str(self.remote), str(self.other))
        for k, v in (("user.name", "o"), ("user.email", "o@example.org")):
            self.g("config", k, v, cwd=self.other)
        self.configure(workspace={"base": "origin/main"}, integrate={"refresh": "fetch", "commands": ["ship {branch}"], "wait_patterns": ["no route"]})

    def on_fetch(self, call):
        self.g("fetch", "-q", "origin", cwd=call["cwd"])

    def on_ship(self, call, how=("--squash",)):
        self.g("pull", "-q", cwd=self.other)
        self.g("fetch", "-q", str(self.p), call["argv"][1], cwd=self.other)
        self.g("merge", "-q", *how, "FETCH_HEAD", cwd=self.other)
        if how == ("--squash",):
            self.g("commit", "-qm", "squashed", cwd=self.other)
        self.g("push", "-q", cwd=self.other)

    def push_other(self, rel="other.txt", text="x\n"):
        self.g("pull", "-q", cwd=self.other)
        self.put(rel, text, self.other)
        self.save("theirs", self.other)
        self.g("push", "-q", cwd=self.other)

    def shipped(self) -> int:
        return self.names().count("ship")

    def test_squash_merge_and_merge_commit(self):
        for how in (("--squash",), ("--no-ff", "-m", "merged")):
            with self.subTest(how):
                self.setUp()
                usual, head = self.on_ship, self.g("rev-parse", "HEAD")
                self.on_ship = lambda call: usual(call, how)
                self.assertEqual(self.loop(), 0)
                self.done()
                self.assertTrue(self.st()["merged"])
                self.assertEqual(self.e.open_items(), [])
                self.assertEqual(self.g("rev-parse", "HEAD"), head)
                ship = next(c for c in self.calls if c["name"] == "ship")
                self.assertEqual(ship["argv"], ["ship", "autoloop/one"])
                self.assertEqual(ship["env"]["AUTOLOOP_TITLE"], "Change one")
                self.assertIn("1. First", Path(ship["env"]["AUTOLOOP_REPORT_FILE"]).read_text(encoding="utf-8"))

    def test_success_without_a_merge(self):
        self.on_ship = lambda call: "queued!"
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "integrate_failed")
        self.assertIn("queued!", self.st()["message"])

    def test_failure_that_did_merge(self):
        usual = self.on_ship
        self.on_ship = lambda call: usual(call) or result(1, "", "timeout")
        self.assertEqual(self.loop(), 0)

    def test_lost_connection_waits(self):
        usual = self.on_ship
        self.on_ship = lambda call: result(1, "", "no route to host") if call["n"] < 3 else usual(call)
        self.assertEqual(self.loop(), 0)
        self.assertEqual(self.shipped(), 3)
        self.assertGreater(self.slept, 10)

    def test_refresh_fails(self):
        usual = self.on_fetch
        self.on_fetch = lambda call: result(1, "", "no route") if call["n"] < 3 else usual(call)
        self.assertEqual(self.loop(), 0)
        self.assertEqual(self.shipped(), 1)
        self.setUp()
        self.on_fetch = lambda call: result(1, "", "permission denied")
        self.assertEqual(self.loop(), 3)
        self.assertIn("permission denied", self.st()["message"])
        self.assertEqual(self.shipped(), 0)

    def test_killed_after_the_merge(self):
        self.killed("on_ship", after=True)
        self.assertEqual(self.loop(), 0)
        self.assertEqual(self.shipped(), 1)

    def test_merge_that_was_reverted(self):
        usual = self.on_ship

        def ship(call):
            usual(call)
            self.g("revert", "--no-edit", "HEAD", cwd=self.other)
            self.g("push", "-q", cwd=self.other)

        self.on_ship = ship
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "merge_undone")
        self.ask("retry")
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.shipped(), 1, "not merged again")

    def test_base_moves_during_the_commands(self):
        usual = self.on_ship
        self.on_ship = lambda call: self.push_other() or usual(call)
        self.assertEqual(self.loop(), 0)
        self.assertIn("the merged result itself was not checked", self.inbox("note")[0]["text"])

    def test_moved_base_that_breaks_a_test(self):
        usual = self.on_critic
        self.on_critic = lambda call: (self.push_other() if call["n"] == 1 else None) or usual(call)
        self.on_run_tests = lambda call: result(1, "broken together") if (call["cwd"] / "other.txt").exists() and not (
            call["cwd"] / "src/fix.py").exists() else None
        self.assertEqual(self.loop(), 0)
        self.assertIn("broken together", self.prompts()[1])
        self.assertIn("Phase: fix", self.prompts()[1])
        again = self.prompts("critic")
        self.assertEqual(len(again), 2)
        self.assertIn("+fix =", again[1])
        self.assertNotIn("other.txt", again[1])
        self.assertNotIn("+a = 1", again[1], "reviewed before, and the same against the new base")
        self.assertEqual((self.shipped(), self.names().count("archive")), (1, 1))

    def test_conflict(self):
        self.on_critic_was = self.on_critic
        self.on_critic = lambda call: self.push_other("src/a.py", "theirs\n") or self.on_critic_was(call)
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "conflict")
        self.assertIn("src/a.py", self.st()["message"])
        self.assertEqual(self.messages("autoloop/one", "main"), ["Change one - 1. First"])
        wt = self.top / "mine"
        self.g("worktree", "add", "-q", str(wt), "autoloop/one", check=False)
        if not (wt / "src").exists():
            wt = Path(self.st()["worktree"])
        self.g("merge", "-q", "origin/main", cwd=wt, check=False)
        self.put("src/a.py", "both\n", wt)
        self.save("resolved by hand", wt)
        if wt == self.top / "mine":
            self.g("worktree", "remove", str(wt))
        self.on_critic = self.on_critic_was
        self.ask("retry")
        self.assertEqual(self.loop(), 0, self.st()["message"])
        self.assertEqual(self.g("show", "main:src/a.py", cwd=self.other), "both")

    def test_person_merges_a_conflict_and_says_so(self):
        self.change("two", TASKS.replace("write a", "write b"))
        self.save("two")
        self.g("push", "-q", "origin", "main")
        self.g("fetch", "-q")
        self.configure(roadmap={"depends_on": {"two": ["one"]}})
        usual = self.on_critic
        self.on_critic = lambda call: (self.push_other("src/a.py", "theirs\n") if call["n"] == 1 else None) or usual(call)
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "conflict")
        self.ask("integrated")
        self.assertEqual(self.inbox("parked"), [])
        self.assertEqual(self.loop(), 0)
        self.done("two")
        self.assertEqual(self.st()["branch"], "autoloop/one", "not built again: the checkout was only never pulled")
        self.assertEqual([c["argv"][1] for c in self.calls if c["name"] == "ship"], ["autoloop/two"])

    def test_base_moves_after_finalizing_and_between_attempts(self):
        usual = self.on_ship

        def ship(call):
            if call["n"] < 3:
                self.push_other(f"o{call['n']}.txt")
                return result(1, "", "rejected: fetch first")
            return usual(call)

        self.on_ship = ship
        for n in (1, 2):
            self.assertEqual(self.loop(), 3)
            self.assertEqual((self.st()["reason"], self.shipped()), ("integrate_failed", n))
            self.ask("retry")
        self.assertEqual(self.loop(), 0)
        self.assertEqual(self.names().count("archive"), 1)
        self.assertEqual(self.names().count("critic"), 1, "the other changes are not the item's")
        tests = [i for i, n in enumerate(self.names()) if n == "run-tests"]
        self.assertGreater(tests[-1], self.names().index("ship"))

    def test_waits_of_an_integrated_item_are_forgotten(self):
        usual = self.on_ship
        self.on_ship = lambda call: result(1, "", "no route") if call["n"] < 3 else usual(call)
        self.assertEqual(self.loop(), 0)
        self.assertEqual(en.load_state(self.p)["waits"], {})

    def test_final_command_that_changes_nothing(self):
        self.configure(frameworks={"openspec": {"finalize": "nothing"}})
        usual = self.on_ship

        def ship(call):
            if call["n"] == 1:
                self.push_other("src/z.py", "z\n")
                return result(1, "", "rejected")
            return usual(call)

        self.on_ship = ship
        self.loop()
        self.assertEqual(self.st()["final_files"], [], "the last commit was the builder's")
        self.ask("retry")
        self.assertEqual(self.loop(), 0)

    def test_check_that_fails_after_finalizing(self):
        self.on_ship = lambda call: self.push_other() or result(1, "", "rejected")
        self.on_run_tests = lambda call: result(1, "broken") if (call["cwd"] / "other.txt").exists() else None
        self.loop()
        self.ask("retry")
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "failed_after_finalize")
        self.assertEqual(self.shipped(), 1)

    def test_base_that_keeps_moving(self):
        self.on_run_tests = lambda call: self.push_other(f"o{call['n']}.txt")
        self.assertEqual(self.loop(), 3)
        self.assertEqual((self.st()["reason"], self.st()["syncs"], self.shipped()), ("base_keeps_moving", 3, 0))
        self.on_run_tests = lambda call: None
        self.ask("retry")
        self.assertEqual(self.loop(), 0)

    def test_commit_added_by_hand(self):
        self.on_ship_was = self.on_ship
        self.on_ship = lambda call: result(1, "", "review missing")
        self.loop()
        wt = self.top / "mine"
        self.g("worktree", "prune")
        self.g("worktree", "add", "-qf", str(wt), "autoloop/one")
        self.put("src/hand.py", "by hand\n", wt)
        self.save("by hand", wt)
        self.g("worktree", "remove", str(wt))
        self.on_ship = self.on_ship_was
        self.ask("retry")
        self.assertEqual(self.loop(), 0)
        self.assertIn("+by hand", self.prompts("critic")[-1])
        n = self.names()
        self.assertLess(n.index("ship"), len(n) - 1 - n[::-1].index("run-tests"))

    def test_killed_around_the_merge_of_the_base(self):
        usual = gw.merge_base_in
        self.addCleanup(setattr, gw, "merge_base_in", usual)
        for after in (False, True):
            with self.subTest(after=after):
                self.setUp()
                critic, moved = LoopCase.on_critic, []
                self.on_critic = lambda call: (moved or moved.append(self.push_other())) and None or critic(self, call)

                def dies(wt, base, step_id):
                    if after:
                        usual(wt, base, step_id)
                    else:
                        subprocess.run(["git", "merge", "-q", "--no-commit", "--no-ff", base], cwd=wt, check=True)
                    self.e.dead = True
                    raise Killed

                gw.merge_base_in = dies
                with self.assertRaises(Killed):
                    self.loop()
                gw.merge_base_in = usual
                tests = self.names().count("run-tests")
                self.assertEqual(self.loop(), 0)
                self.assertGreater(self.names().count("run-tests"), tests)
                self.assertEqual(self.g("log", "--merges", "--format=%h", "main..autoloop/one").count("\n"), 0, "one merge")
                self.assertEqual(self.shipped(), 1)

    def test_five_items_in_one_run(self):
        for i in "bcdef":
            self.change(i, TASKS.replace("write a", f"write {i}"))
        self.save("more")
        self.g("push", "-q", "origin", "main")
        self.g("fetch", "-q")
        self.configure(limits={"max_open_items": 1}, roadmap={"depends_on": {"c": ["b"]}})
        self.assertEqual(self.loop(), 0, self.said[-3:])
        self.assertEqual(self.shipped(), 6)
        self.assertEqual(self.g("merge-base", "--is-ancestor", self.st("b")["merged"], "autoloop/c"), "")


class Cleaning(LoopCase):
    def wt(self) -> Path:
        return self.top / ".autoloop-worktrees/proj/autoloop/one"

    def test_after_item_runs_first_and_a_failure_is_only_reported(self):
        self.configure(cleanup={"after_item": ["down", "broken"], "after_run": ["sweep"]})
        seen = []
        self.on_down = lambda call: seen.append((call["cwd"] == self.wt(), self.wt().exists(), call["env"]["AUTOLOOP_ITEM"], call["env"]["AUTOLOOP_PROJECT"]))
        self.on_broken = lambda call: result(1, "", "cannot stop")
        self.assertEqual(self.loop(), 0)
        self.done()
        self.assertEqual(seen, [(True, True, "openspec_one", "proj")])
        self.assertEqual(self.names()[-3:], ["down", "broken", "sweep"])
        self.assertIn("cannot stop", self.st()["notes"][-1])
        self.assertFalse(self.wt().exists())

    def test_worktree_kept_until_merged(self):
        self.configure(workspace={"remove": "merged"})
        self.assertEqual(self.loop(), 0)
        self.assertTrue(self.wt().exists())
        report = (self.p / ".autoloop/REPORT.md").read_text(encoding="utf-8")
        self.assertIn("its worktree stays", report)
        self.assertRegex(report, r"\(\d+ MB\)")
        self.g("merge", "-q", "autoloop/one")
        self.assertEqual(self.loop(), 0)
        self.assertFalse(self.wt().exists())

    def test_parked_item_gets_its_worktree_again(self):
        self.configure(rounds={"max_fix": 0})
        self.on_critic = lambda call: result(1, "", "x")
        self.assertEqual(self.loop(), 3)
        self.assertEqual(self.st()["reason"], "critic_errors")
        self.assertFalse(self.wt().exists(), "everything is committed")
        self.on_critic = lambda call: LoopCase.on_critic(self, call)
        self.ask("retry")
        self.assertEqual(self.loop(), 0)
        self.setUp()
        self.configure(workspace={"remove": "merged"})
        self.on_critic = lambda call: result(1, "", "x")
        self.loop()
        self.assertTrue(self.wt().exists(), "the build output is kept as well")

    def test_killed_during_a_removal(self):
        usual = gw.remove_worktree
        self.addCleanup(setattr, gw, "remove_worktree", usual)

        def cut_off(project, wt, *a, **k):
            gw.remove_worktree = usual
            (Path(wt) / ".git").unlink()
            (Path(wt) / "src/a.py").unlink()
            self.e.dead = True
            raise Killed

        gw.remove_worktree = cut_off
        with self.assertRaises(Killed):
            self.loop()
        self.assertTrue(self.wt().exists())
        self.assertEqual(self.loop(), 0)
        self.assertFalse(self.wt().exists())
        self.assertEqual(self.e.state["removals"], [])
        self.assertIn("a = ", self.g("show", "autoloop/one:src/a.py"))

    def test_removal_that_fails_is_tried_again(self):
        usual, tries = gw.remove_worktree, []
        self.addCleanup(setattr, gw, "remove_worktree", usual)

        def busy(*a, **k):
            tries.append(1)
            if len(tries) < 3:
                raise OSError("in use")
            return usual(*a, **k)

        gw.remove_worktree = busy
        self.change("two", TASKS)
        self.save("two")
        self.assertEqual(self.loop(), 0)
        self.assertFalse(self.wt().exists())
        self.assertEqual(self.e.state["removals"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
