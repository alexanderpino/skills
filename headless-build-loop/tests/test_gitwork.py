# /// script
# requires-python = ">=3.10"
# dependencies = ["PyYAML==6.0.5"]
# ///
"""Tests for worktrees, commits and merges, on temporary repositories.

    uv run --script tests/test_gitwork.py
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import gitwork as gw  # noqa: E402


class Repo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """One repository per class, copied for each test: starting git is slow on Windows."""
        super().setUpClass()
        cls.model = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(cls.model.cleanup)
        repo = Path(cls.model.name)
        me = cls()
        me.g("init", "-q", "-b", "main", cwd=repo)
        with open(repo / ".git/config", "a") as fh:
            fh.write("[user]\nemail = t@example.org\nname = t\n[core]\nautocrlf = false\n[commit]\ngpgsign = false\n")
        me.put("src/a.txt", "".join(f"{i}\n" for i in range(1, 21)), repo)
        me.put(".gitignore", "cache/\n*.log\n", repo)
        cls.start = me.save("start", repo)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.top = Path(self.tmp.name).resolve()
        self.repo = self.top / "repo"
        shutil.copytree(self.model.name, self.repo)
        self.log = self.top / "logs" / "step"

    def g(self, *args, cwd=None):
        return subprocess.run(["git", "-c", "core.autocrlf=false", *args], cwd=cwd or self.repo, check=True, capture_output=True, text=True).stdout.strip()

    def put(self, rel, text, at=None):
        p = (at or self.repo) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")

    def save(self, msg, at=None):
        self.g("add", "-A", cwd=at)
        self.g("commit", "-qm", msg, cwd=at)
        return self.g("rev-parse", "HEAD", cwd=at)

    def tree(self, branch="autoloop/x", base="main") -> Path:
        wt = self.top / "trees" / branch
        gw.add_worktree(self.repo, wt, branch, base)
        return wt


class WorktreeTests(Repo):
    def test_checkout_stays_as_it_was(self):
        self.put("src/a.txt", "uncommitted\n")
        self.put("notes.md", "mine\n")
        before = self.g("status", "--porcelain")
        wt = self.tree()
        self.put("src/b.txt", "new\n", wt)
        self.assertEqual(gw.commit(wt, ["src/b.txt"], "m", "i/s1", self.log)[0], True)
        self.assertEqual(self.g("status", "--porcelain"), before)
        self.assertEqual((self.repo / "src/a.txt").read_text(), "uncommitted\n")
        self.assertEqual(self.g("show", "--name-only", "--format=", "autoloop/x"), "src/b.txt")

    def test_existing_branch_is_never_reused_for_a_fresh_item(self):
        self.g("branch", "autoloop/x")
        self.assertEqual(gw.free_branch(self.repo, "autoloop/x"), "autoloop/x-2")
        self.g("branch", "autoloop/x-2")
        self.assertEqual(gw.free_branch(self.repo, "autoloop/x"), "autoloop/x-3")

    def test_removed_worktree_comes_back_from_its_branch(self):
        wt = self.tree()
        self.put("src/b.txt", "new\n", wt)
        gw.commit(wt, ["src/b.txt"], "m", "i/s1", self.log)
        gw.remove_worktree(self.repo, wt)
        self.assertFalse(wt.exists())
        gw.add_worktree(self.repo, wt, "autoloop/x", "main")
        self.assertTrue((wt / "src/b.txt").exists())

    def test_unsaved_work_is_never_removed(self):
        wt = self.tree()
        for rel in ("src/a.txt", "unknown.txt"):
            self.put(rel, "work\n", wt)
            with self.assertRaises(gw.GitError):
                gw.remove_worktree(self.repo, wt)
            self.assertEqual((wt / rel).read_text(), "work\n")
            (wt / rel).unlink() if rel == "unknown.txt" else self.g("restore", rel, cwd=wt)

    def test_files_from_setup_and_build_output_do_not_keep_it(self):
        wt = self.tree()
        self.put("local.json", "{}", wt)
        self.put("cache/big.o", "x", wt)
        os.chmod(wt / "cache/big.o", 0o444)
        gw.remove_worktree(self.repo, wt, {"local.json"})
        self.assertFalse(wt.exists())

    def test_submodule_does_not_keep_it(self):
        sub = self.top / "sub"
        self.g("init", "-q", str(sub))
        self.put("s.txt", "s", sub)
        for k, v in (("user.email", "t@example.org"), ("user.name", "t")):
            self.g("config", k, v, cwd=sub)
        self.save("sub", sub)
        self.g("-c", "protocol.file.allow=always", "submodule", "add", "-q", sub.as_posix(), "ext")
        self.save("with submodule")
        wt = self.tree()
        self.g("-c", "protocol.file.allow=always", "submodule", "update", "-q", "--init", cwd=wt)
        self.assertTrue((wt / "ext/s.txt").exists())
        gw.remove_worktree(self.repo, wt)
        self.assertFalse(wt.exists())

    def test_linked_folder_is_not_followed(self):
        shared = self.top / "shared"
        self.put("keep.txt", "keep", shared)
        wt = self.tree()
        (wt / "cache").mkdir()
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(wt / "cache" / "link"), str(shared)], check=True, capture_output=True)
        else:
            (wt / "cache" / "link").symlink_to(shared)
        gw.remove_worktree(self.repo, wt)
        self.assertFalse(wt.exists())
        self.assertEqual((shared / "keep.txt").read_text(), "keep")

    @unittest.skipUnless(os.name == "nt", "only Windows locks open files")
    def test_file_in_use_can_be_removed_later(self):
        wt = self.tree()
        self.put("cache/used.o", "x", wt)
        with open(wt / "cache/used.o"):
            with self.assertRaises((OSError, gw.GitError)):
                gw.remove_worktree(self.repo, wt)
        gw.remove_worktree(self.repo, wt)
        self.assertFalse(wt.exists())

    def test_problem(self):
        self.assertIsNone(gw.problem(self.repo))
        self.assertIn("top folder", gw.problem(self.repo / "src"))
        plain = self.top / "plain"
        plain.mkdir()
        self.assertIn("git init", gw.problem(plain))
        self.g("init", "-q", cwd=plain)
        self.assertIn("no commit", gw.problem(plain))


class ChangeTests(Repo):
    def test_files_are_sorted_by_what_may_happen(self):
        self.put("README.md", "r\n")
        self.put("conf/.env", "secret\n")
        self.save("more")
        wt = self.tree()
        for rel in ("src/a.txt", "src/né w.txt", "README.md", "conf/.env", ".coverage", "local.json", "cache/x"):
            self.put(rel, "changed\n", wt)
        c = gw.changes(wt, ["src/**"], ["**/.env"], {"local.json"})
        self.assertEqual((sorted(c.commit), c.outside, c.protected, c.strays),
                         (["src/a.txt", "src/né w.txt"], ["README.md"], ["conf/.env"], [".coverage"]))
        self.assertEqual(gw.ignored(wt, ["src/a.txt", "cache/x"]), ["cache/x"])

    def test_what_the_agent_staged_or_deleted_counts_as_a_change(self):
        wt = self.tree()
        self.put("README.md", "x\n", wt)
        self.g("add", "README.md", cwd=wt)
        self.g("rm", "-q", "src/a.txt", cwd=wt)
        c = gw.changes(wt, ["src/**"], [])
        self.assertEqual((c.commit, c.outside, c.strays), (["src/a.txt"], ["README.md"], []))
        ok, sha = gw.commit(wt, c.commit, "m", "i/s", self.log)
        self.assertEqual(self.g("show", "--name-status", "--format=", sha), "D\tsrc/a.txt")

    def test_back_to_head_keeps_unknown_files_aside(self):
        wt = self.tree()
        self.put("src/a.txt", "x\n", wt)
        self.put("new.txt", "n\n", wt)
        self.put("local.json", "{}", wt)
        gw.back_to_head(wt, self.top / "aside", {"local.json"})
        self.assertEqual(gw.unsaved(wt, {"local.json"}), [])
        self.assertTrue((wt / "local.json").exists())
        self.assertEqual((self.top / "aside/new.txt").read_text(), "n\n")


class CommitTests(Repo):
    def test_names_with_spaces_stars_and_accents(self):
        wt = self.tree()
        names = ["src/a b.txt", "src/é.txt", "src/[x].txt"]
        for n in names:
            self.put(n, "x\n", wt)
        self.put("src/x.txt", "not named\n", wt)
        ok, sha = gw.commit(wt, names, "m", "i/s1", self.log)
        self.assertTrue(ok, sha)
        shown = self.g("-c", "core.quotepath=off", "show", "--name-only", "-z", "--format=", sha)
        self.assertEqual(shown.count("src/"), 3)
        self.assertNotIn("src/x.txt", shown)

    def test_step_is_found_again_and_nothing_makes_no_commit(self):
        wt = self.tree()
        self.put("src/b.txt", "x\n", wt)
        _, sha = gw.commit(wt, ["src/b.txt"], "title", "ab12/commit-1", self.log)
        self.assertEqual(gw.commit_of_step(wt, "main", "ab12/commit-1"), sha)
        self.assertIsNone(gw.commit_of_step(wt, "main", "ab12/commit"))
        self.assertIsNone(gw.commit_of_step(wt, "main", "zz99/commit-1"))
        self.assertEqual(gw.commit(wt, [], "m", "i/s2", self.log), (True, ""))

    def test_commit_hook_is_not_bypassed(self):
        hook = self.repo / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\necho 'no tabs please'\nexit 1\n", newline="\n")
        hook.chmod(0o755)
        wt = self.tree()
        self.put("src/b.txt", "x\n", wt)
        ok, out = gw.commit(wt, ["src/b.txt"], "m", "i/s", self.log)
        self.assertFalse(ok)
        self.assertIn("no tabs please", out)
        self.assertEqual(self.g("rev-parse", "HEAD", cwd=wt), self.start)


class MergeTests(Repo):
    def item(self, line="10", to="ten", branch="autoloop/x", base="main") -> str:
        wt = self.tree(branch, base)
        text = (wt / "src/a.txt").read_text().replace(f"\n{line}\n", f"\n{to}\n")
        self.put("src/a.txt", text, wt)
        return self.save("item", wt)

    def seen(self, tip, start=None):
        state, at = gw.merge_state(self.repo, start or self.start, tip, "main")
        return at if state == gw.MERGED else state

    def squash(self, branch="autoloop/x") -> str:
        self.g("merge", "-q", "--squash", branch)
        return self.save("squash")

    def edit(self, old, new, msg="later") -> str:
        self.put("src/a.txt", (self.repo / "src/a.txt").read_text().replace(old, new))
        return self.save(msg)

    def test_not_merged(self):
        tip = self.item()
        self.put("other.txt", "x\n")
        self.save("other")
        self.assertEqual(self.seen(tip), gw.NOT_MERGED)
        self.assertEqual(self.seen(self.start), gw.NOT_MERGED, "an item without commits")

    def test_merge_commit(self):
        tip = self.item()
        self.g("merge", "-q", "--no-ff", "-m", "merge", "autoloop/x")
        self.assertEqual(self.seen(tip), self.g("rev-parse", "main"))

    def test_squash_merge_is_seen_even_when_the_base_changes_the_same_lines_later(self):
        tip = self.item()
        self.put("other.txt", "x\n")
        self.save("other")
        squash = self.squash()
        self.assertEqual(self.seen(tip), squash)
        self.edit("ten", "TEN")
        self.assertEqual(self.seen(tip), squash)

    def test_a_merge_that_was_taken_out_again_is_for_the_person(self):
        tip = self.item()
        self.squash()
        self.edit("\nten\n", "\n10\n", "revert")
        self.assertEqual(self.seen(tip), gw.UNSURE)

    def test_squash_with_repeated_lines(self):
        """Applying the item once more to the squash commit conflicts here, though it was clean."""
        self.put("r.txt", "\n".join("b{dax}}ya") + "\n")
        start = self.save("repeated")
        wt = self.tree("autoloop/r")
        self.put("r.txt", "\n".join("b{a}}ya") + "\n", wt)
        tip = self.save("item", wt)
        self.put("r.txt", "\n".join("b{ax}ya") + "\n")
        self.save("base moved")
        squash = self.squash("autoloop/r")
        self.assertIsNone(gw._applied(self.repo, start, tip, squash))
        self.assertEqual(self.seen(tip, start), squash)

    def test_deleted_file_that_the_base_edits_is_not_merged(self):
        wt = self.tree()
        (wt / "src/a.txt").unlink()
        tip = self.save("delete", wt)
        self.edit("\n10\n", "\nzehn\n")
        self.assertEqual(self.seen(tip), gw.NOT_MERGED)

    def test_item_on_top_of_a_squashed_dependency_whose_lines_changed_later(self):
        a = self.item()
        b = self.item("5", "five", "autoloop/y", "autoloop/x")
        self.squash()
        self.edit("ten", "TEN")
        self.assertEqual(self.seen(b, start=a), gw.NOT_MERGED)
        self.edit("\n5\n", "\nfive\n", "squash of y")
        self.assertEqual(self.seen(b, start=a), self.g("rev-parse", "main"))

    def test_merge_left_halfway_by_a_stopped_loop(self):
        tip = self.item()
        wt = self.top / "trees/autoloop/x"
        self.edit("\n10\n", "\nzehn\n")
        subprocess.run(["git", "merge", "main"], cwd=wt, capture_output=True)
        self.assertTrue(gw.unsaved(wt))
        gw.abort_merge(wt)
        self.assertEqual(gw.unsaved(wt), [])
        self.assertEqual(gw.resolve(wt, "HEAD"), tip)

    def test_base_merged_in(self):
        tip = self.item()
        wt = self.top / "trees/autoloop/x"
        self.put("other.txt", "x\n")
        self.save("other")
        self.assertEqual(gw.merge_base_in(wt, "main", "i/sync-1"), [])
        self.assertTrue((wt / "other.txt").exists())
        self.assertTrue(gw.is_ancestor(self.repo, tip, "autoloop/x"), "reviewed commits stay")
        self.assertIsNotNone(gw.commit_of_step(wt, "main", "i/sync-1"))

    def test_conflict_changes_nothing(self):
        tip = self.item()
        wt = self.top / "trees/autoloop/x"
        self.put("src/a.txt", (self.repo / "src/a.txt").read_text().replace("\n10\n", "\nzehn\n"))
        self.save("other")
        self.assertEqual(gw.merge_base_in(wt, "main", "i/sync-1"), ["src/a.txt"])
        self.assertEqual(gw.resolve(wt, "HEAD"), tip)
        self.assertEqual(gw.unsaved(wt), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
