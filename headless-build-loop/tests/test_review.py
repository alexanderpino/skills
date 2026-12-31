# /// script
# requires-python = ">=3.10"
# dependencies = ["PyYAML==6.0.5"]
# ///
"""Tests for the review packet, coverage, findings and levels.    uv run --script tests/test_review.py"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import review as rv  # noqa: E402

LIMIT = 6000


class Repo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.r = Path(self.tmp.name).resolve()
        self.g("init", "-q", "-b", "main")
        with open(self.r / ".git/config", "a") as fh:
            fh.write("[user]\nemail = t@example.org\nname = t\n[core]\nautocrlf = false\n")
        self.base = self.save({"a.py": "".join(f"line {i}\n" for i in range(1, 41)), "gone.txt": "x\n", "keep.txt": "k\n"})

    def g(self, *args):
        return subprocess.run(["git", *args], cwd=self.r, check=True, capture_output=True, text=True).stdout.strip()

    def save(self, files):
        for rel, text in files.items():
            p = self.r / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.unlink() if text is None else p.write_bytes(text if isinstance(text, bytes) else text.encode())
        self.g("add", "-A")
        self.g("commit", "-qm", "x")
        return self.g("rev-parse", "HEAD")

    def packet(self, head, record=None, base=None, docs=None, exclude=(), denied=(), limit=LIMIT):
        return rv.code_packet(self.r, base or self.base, head, record or {}, docs or {}, limit, list(exclude), list(denied))

    def reviewed(self, head, base=None):
        return {"head": head, "base": base or self.base, "covered": self.packet(head, base=base).digests}


class PacketTests(Repo):
    def test_attributes_cannot_hide_a_file(self):
        head = self.save({".gitattributes": "*.py -diff\n*.txt binary\n", "a.py": "SECRETLY CHANGED\n", "é b.txt": "spaced\n"})
        text = "\n".join(self.packet(head).parts)
        self.assertIn("+SECRETLY CHANGED", text)
        self.assertIn("+spaced", text)
        self.assertIn("é b.txt: +1 -0", self.packet(head).files)

    def test_every_changed_line_is_in_a_part(self):
        big = [f"value {i} {'y' * (i % 90)}" for i in range(5000)]
        head = self.save({"big.txt": "\n".join(big) + "\n", "min.js": "z" * 20000 + "END", "gone.txt": None})
        p = self.packet(head)
        self.assertGreater(len(p.parts), 20)
        self.assertLessEqual(max(map(len, p.parts)), LIMIT + 200)
        text = "\n".join(p.parts)
        for line in big:
            self.assertIn(f"+{line}\n", text)
        self.assertEqual(text.count("z"), 20000)
        self.assertIn("END", text)
        self.assertIn("-x\n", text, "a deleted file too")
        at = re.search(r"@@ -\d+ \+(\d+) @@ \(part of a longer hunk\)\n\+value (\d+) ", p.parts[5])
        self.assertEqual(int(at.group(1)), int(at.group(2)) + 1, "a piece says at which line it starts")

    def test_change_at_the_end_of_a_long_file(self):
        base = self.save({"long.txt": "".join(f"{i}\n" for i in range(3000))})
        head = self.save({"long.txt": "".join(f"{i}\n" if i != 2900 else "FAULT\n" for i in range(3000))})
        p = self.packet(head, base=base)
        self.assertEqual(len(p.parts), 1)
        self.assertIn("+FAULT", p.parts[0])

    def test_content_that_looks_like_a_diff_header(self):
        head = self.save({"a.py": "x\rdiff --git a/q b/q\r\ndiff --git a/z b/z\n@@ -1 +1 @@\n", "b.txt": "\x0c\u2028x\n"})
        self.assertEqual([f.path for f in rv.diff(self.r, self.base, head)], ["a.py", "b.txt"])
        self.assertIn("+diff --git a/z b/z", "".join(self.packet(head).parts))

    def test_what_is_not_reviewed_is_named(self):
        head = self.save({"pic.png": b"\x89PNG\0\0", "x.lock": "LOCKED\n", "conf/.env": "TOKEN-VALUE\n", "a.py": "new\n"})
        p = self.packet(head, exclude=["**/*.lock"], denied=["**/.env"])
        self.assertEqual(p.not_reviewed, ["conf/.env (protected)", "pic.png (binary)", "x.lock (excluded by the project)"])
        for text in p.parts:
            self.assertNotIn("TOKEN-VALUE", text)
            self.assertNotIn("LOCKED", text)
        self.assertEqual(p.files.count("NOT REVIEWED"), 3)

    def test_rename_of_a_protected_file(self):
        base = self.save({"conf/.env": "TOKEN-VALUE\n" * 9})
        self.g("mv", "conf/.env", "plain.txt")
        head = self.save({"plain.txt": "TOKEN-VALUE\n" * 9 + "more\n"})
        self.assertNotIn("TOKEN-VALUE", "".join(self.packet(head, base=base, denied=["**/.env"]).parts))

    def test_plan_goes_with_every_part_or_in_parts_of_its_own(self):
        head = self.save({"big.txt": "some words\n" * 2000})
        p = self.packet(head, docs={"plan.md": "THE PLAN\n"})
        self.assertGreater(len(p.parts), 2)
        self.assertTrue(all("THE PLAN" in x for x in p.parts))
        long = {"design.md": "text\n" * 3000 + "LAST LINE\n"}
        p = self.packet(head, docs=long)
        self.assertTrue(any("LAST LINE" in x for x in p.parts))
        self.assertTrue(any("LAST LINE" in x for x in rv.plan_packet(long, {}, LIMIT).parts))
        self.assertLessEqual(max(map(len, p.parts)), LIMIT + 200)


class LaterReviewTests(Repo):
    def test_after_a_fix_only_the_new_lines(self):
        a = self.save({"a.py": "first\n" * 30, "b.txt": "b\n"})
        b = self.save({"a.py": "first\n" * 30 + "fixed\n"})
        p = self.packet(b, self.reviewed(a), docs={"plan.md": "PLAN"})
        text = "".join(p.parts)
        self.assertIn("+fixed", text)
        self.assertNotIn("+first", text)
        self.assertNotIn("PLAN", text)
        self.assertIn("b.txt: +1 -0 (you reviewed this before)", p.files)
        self.assertEqual(self.packet(b, self.reviewed(b)).parts, [])

    def test_change_taken_back_is_shown(self):
        a = self.save({"b.txt": "b\n", "keep.txt": "other\n"})
        b = self.save({"keep.txt": "k\n"})
        p = self.packet(b, self.reviewed(a))
        self.assertIn("-other", "".join(p.parts))
        self.assertIn("keep.txt: no longer changed", p.files)

    def test_rebased_branch_is_reviewed_again(self):
        a = self.save({"b.txt": "b\n"})
        self.g("commit", "-q", "--amend", "-m", "other")
        self.assertIn("+b", "".join(self.packet(self.g("rev-parse", "HEAD"), self.reviewed(a)).parts))

    def test_merged_base_brings_nothing_of_others(self):
        lines = [f"line {i}\n" for i in range(1, 41)]
        self.g("checkout", "-qb", "item")
        a = self.save({"a.py": "".join(lines[:30] + ["mine\n"] + lines[30:]), "b.txt": "b\n"})
        record = self.reviewed(a)
        self.g("checkout", "-q", "main")
        # 5,000 foreign lines, some above our change in the same file
        base = self.save({"other.txt": "foreign\n" * 5000, "a.py": "foreign\n" * 3 + "".join(lines)})
        self.g("checkout", "-q", "item")
        self.g("merge", "-q", "--no-edit", "main")
        merged = self.g("rev-parse", "HEAD")
        self.assertEqual(self.packet(merged, record, base=base).parts, [])
        head = self.save({"b.txt": "b\nfix\n"})
        p = self.packet(head, record, base=base)
        self.assertEqual(len(p.parts), 1)
        self.assertIn("+fix", p.parts[0])
        self.assertNotIn("foreign", p.parts[0] + p.files)
        self.assertNotIn("other.txt", p.files)


def answer(findings=(), earlier=(), score=None):
    return {"verdict": "pass", "findings": [{"severity": s, "title": t, "where": "", "evidence": "", "fix": ""}
                                            for s, t in findings], "earlier": dict(earlier), "score": score, "raise_to": None}


class FindingTests(unittest.TestCase):
    def setUp(self):
        self.rec = {}
        rv.merge(self.rec, "c", [answer([("high", "leak"), ("low", "name")]), answer([("medium", "race"), ("high", "leak")])], ["high", "medium"])

    def test_ids_and_blocking(self):
        self.assertEqual({i: (f["title"], f["blocking"]) for i, f in rv.open_findings(self.rec).items()},
                         {"c-1": ("leak", True), "c-2": ("name", False), "c-3": ("race", True)})

    def test_closing(self):
        for answers, still_open in (
                ([answer(earlier=[("c-1", "resolved")]), answer()], {"c-3"}),        # one part mentions it
                ([answer(earlier=[("c-1", "resolved")]), answer(earlier=[("c-1", "open")])], {"c-1", "c-3"}),
                ([answer()], {"c-1", "c-3"}),                                         # nobody mentions it
                ([answer(earlier=[("c-1", "withdrawn"), ("c-3", "resolved")])], set())):
            self.setUp()
            rv.merge(self.rec, "c", answers, ["high", "medium"])
            self.assertEqual(set(rv.open_findings(self.rec, True)), still_open)

    def test_new_finding_never_takes_an_old_id(self):
        rv.merge(self.rec, "c", [answer([("high", "new")], [("c-3", "resolved")])], ["high"])
        self.assertEqual(self.rec["findings"]["c-4"]["title"], "new")

    def test_lowest_score_of_the_parts_counts(self):
        rv.merge(self.rec, "c", [answer(score=9), answer(score=6.5), answer()], [])
        self.assertEqual(self.rec["score"], 6.5)

    def test_answers(self):
        ok, _ = rv.parse_answer('Thoughts {x}\n```json\n{"verdict":"PASS","score":8,"raise_to":"heavy","findings":[],'
                                '"earlier":[{"id":"c-1","status":"Resolved"},{"id":"c-2","status":"maybe"}]}\n```')
        self.assertEqual((ok["verdict"], ok["score"], ok["raise_to"], ok["earlier"]), ("pass", 8.0, "heavy", {"c-1": "resolved"}))
        ok, _ = rv.parse_answer('{"verdict": "fail", "findings": [{"severity": "weird", "title": "t"}]}')
        self.assertEqual(ok["findings"][0]["severity"], "high", "an unknown severity counts as high")
        for bad in ("fine overall!", '{"verdict": "maybe"}', '{"verdict": "fail", "findings": []}', '{"score": 3}'):
            self.assertIsNone(rv.parse_answer(bad)[0], bad)


class LevelTests(unittest.TestCase):
    RULES = [{"level": "light", "max_lines": 50, "max_files": 3}, {"level": "heavy", "paths": ["src/net/**"]},
             {"level": "heavy", "min_lines": 2000}, {"level": "light", "paths": ["docs/**"]}]

    def test_boundaries(self):
        for paths, added, want in (
                (["src/a"], 50, "light"), (["src/a"], 51, "normal"), (["a", "b", "c"], 50, "light"),
                (["a", "b", "c", "d"], 50, "normal"), (["src/a"], 1999, "normal"), (["src/a"], 2000, "heavy"),
                (["src/net/x"], 12, "heavy"), (["docs/a", "docs/b"], 900, "light"), (["docs/a", "src/a"], 900, "normal")):
            self.assertEqual(rv.level_by_rule(self.RULES, paths, added)[0], want, (paths, added))
        self.assertEqual(rv.level_by_rule([], ["a"], 5), ("normal", "no rule matched"))

    def test_plan(self):
        self.assertEqual(rv.plan_level(self.RULES, {"p": "Change `src/net/socket.py`."})[0], "heavy")
        self.assertEqual(rv.plan_level(self.RULES, {"p": "Change `docs/a.md`."})[0], "normal", "no diff yet, so never light")
        self.assertEqual(rv.plan_level([], {"p": "x\n**Review-Level:** heavy\n"}), ("heavy", "Review-Level in the plan"))
        self.assertEqual(rv.plan_level(self.RULES, {"p": "src/net/a\nReview-Level: light"})[0], "heavy", "a mark only raises")

    def test_choice_of_critics(self):
        cs = [{"name": n, "provider": p} for n, p in (("a", "x"), ("b", "x"), ("c", "y"))]
        names = lambda spec: [c["name"] for c in rv.choose(cs, spec) or []]  # noqa: E731
        self.assertEqual(names({"critics": 1}), ["a"])
        self.assertEqual(names({"critics": 2}), ["a", "b"])
        self.assertEqual(names({"critics": 2, "distinct_providers": True}), ["a", "c"])
        self.assertIsNone(rv.choose(cs, {"critics": 3, "distinct_providers": True}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
