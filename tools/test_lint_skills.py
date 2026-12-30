"""Tests for tools/lint_skills.py. Run: python3 -m unittest tools/test_lint_skills.py"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lint_skills as ls  # noqa: E402

GOOD_FM = "---\nname: {name}\ndescription: Does a thing. Use when the user asks for a thing.\n---\n"


def make_skill(root: Path, name: str, body: str = "# Skill\n", fm: str | None = None,
               files: dict[str, str | bytes] | None = None, evals: bool = True) -> Path:
    d = root / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text((fm if fm is not None else GOOD_FM.format(name=name)) + body,
                                encoding="utf-8")
    if evals:
        (d / "evals").mkdir()
        (d / "evals" / "evals.json").write_text('{"evals": []}', encoding="utf-8")
    for rel, content in (files or {}).items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            p.write_bytes(content)
        else:
            p.write_text(content, encoding="utf-8")
    return d


def rules(violations) -> list[str]:
    return sorted(v.rule for v in violations)


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def lint(self, name, live=None, retired=frozenset()):
        live = live if live is not None else {name}
        return ls.lint_skill(self.root / name, self.root, set(live), set(retired))


class FrontmatterTests(Base):
    def test_good_skill_has_no_violations(self):
        make_skill(self.root, "good-skill")
        self.assertEqual(self.lint("good-skill"), [])

    def test_folded_description_is_read_as_its_text(self):
        fm = "---\nname: folded\ndescription: >-\n  First line\n  second line.\nlicense: MIT\n---\n"
        self.assertEqual(ls.parse_frontmatter(fm + "body")["description"], "First line second line.")

    def test_literal_and_quoted_and_nested_values(self):
        fm = ('---\nname: "q-name"\ndescription: |\n  a\n  b\nmetadata:\n  invocation: user\n'
              "argument-hint: <idea>\n---\n")
        d = ls.parse_frontmatter(fm)
        self.assertEqual(d["name"], "q-name")
        self.assertEqual(d["description"], "a\nb")
        self.assertEqual(d["argument-hint"], "<idea>")

    def test_unreadable_frontmatter_fails_closed(self):
        for bad in ("no frontmatter", "---\nname: x\n", "---\nname x\n---\n"):
            with self.assertRaises(ls.FrontmatterError, msg=bad):
                ls.parse_frontmatter(bad)
        make_skill(self.root, "broken", fm="---\nname broken\n---\n")
        self.assertEqual(rules(self.lint("broken")), ["frontmatter"])

    def test_description_over_1024_characters(self):
        fm = "---\nname: long-desc\ndescription: >-\n" + ("  " + "x" * 100 + "\n") * 11 + "---\n"
        v = self.lint_one(fm, "long-desc")
        self.assertEqual(rules(v), ["description"])
        self.assertEqual(v[0].measure, 1110)

    def test_missing_description(self):
        self.assertEqual(rules(self.lint_one("---\nname: no-desc\n---\n", "no-desc")), ["description"])

    def lint_one(self, fm, name):
        make_skill(self.root, name, fm=fm)
        return self.lint(name)


class NameTests(Base):
    def test_name_must_match_folder(self):
        make_skill(self.root, "folder-a", fm=GOOD_FM.format(name="folder-b"))
        self.assertEqual(rules(self.lint("folder-a")), ["name"])

    def test_name_format_and_reserved_words(self):
        for bad in ("Bad-Case", "double--hyphen", "-lead", "claude-helper", "my-anthropic", "x" * 65):
            with self.subTest(bad=bad):
                self.assertTrue(ls.name_problems(bad, bad), bad)
        self.assertEqual(ls.name_problems("spec-writer", "spec-writer"), [])


class SizeAndLayoutTests(Base):
    def test_skill_md_over_500_lines(self):
        make_skill(self.root, "big", body="line\n" * 500)
        v = self.lint("big")
        self.assertEqual(rules(v), ["skill-size"])
        self.assertGreater(v[0].measure, 500)

    def test_script_over_1000_lines_but_tests_do_not_count(self):
        make_skill(self.root, "s", files={
            "scripts/tool.py": "x = 1\n" * 1001 + "# --selftest --help\n",
            "scripts/test_tool.py": "y = 2\n" * 3000,
        })
        self.assertEqual(rules(self.lint("s")), ["script-size"])

    def test_asset_over_300_lines_and_big_binary(self):
        make_skill(self.root, "a", files={
            "assets/example.json": "{}\n" * 301,
            "assets/blob.bin": b"\xff\xfe" * 60_000,
        })
        self.assertEqual(rules(self.lint("a")), ["asset-bytes", "asset-size"])

    def test_package_marker_and_archive(self):
        make_skill(self.root, "p", files={
            "scripts/pkg/__init__.py": "",
            "scripts/pkg/core.py": "# --selftest --help\n",
            "assets/starter.tar.gz": b"\x1f\x8b",
        })
        self.assertEqual(rules(self.lint("p")), ["archive", "package"])

    def test_scripts_need_a_test_or_selftest(self):
        make_skill(self.root, "untested", files={"scripts/run.py": "# --help\n"})
        self.assertEqual(rules(self.lint("untested")), ["tests"])
        make_skill(self.root, "selftested", files={"scripts/run.py": "if '--selftest': pass  # --help\n"})
        self.assertEqual(self.lint("selftested"), [])
        make_skill(self.root, "tested", files={"scripts/run.py": "import argparse\n", "tests/test_run.py": "x\n"})
        self.assertEqual(self.lint("tested"), [])

    def test_messages_name_the_skill(self):
        fm = "---\nname: wordy\ndescription: " + "x" * 1100 + "\n---\n"
        make_skill(self.root, "wordy", fm=fm, body="line\n" * 500)
        for v in self.lint("wordy"):
            self.assertIn("wordy", v.message)

    def test_evals_missing_or_unparseable(self):
        make_skill(self.root, "no-evals", evals=False)
        self.assertEqual(rules(self.lint("no-evals")), ["evals"])
        make_skill(self.root, "bad-evals", files={"evals/broken.json": "{nope"})
        self.assertEqual(rules(self.lint("bad-evals")), ["evals-json"])


class LinkTests(Base):
    def test_broken_relative_link(self):
        make_skill(self.root, "l", body="See [ref](references/missing.md) and [ok](references/a.md).\n",
                   files={"references/a.md": "[back](../SKILL.md#top)\n"})
        v = self.lint("l")
        self.assertEqual(rules(v), ["link"])
        self.assertIn("references/missing.md", v[0].key)

    def test_links_in_code_external_and_placeholders_are_ignored(self):
        body = ("```\n[x](nowhere.md)\n```\n`[y](also-nowhere.md)`\n"
                "[web](https://example.com) [anchor](#a) [hole](<path>.md) [mail](mailto:a@b.c)\n")
        make_skill(self.root, "c", body=body)
        self.assertEqual(self.lint("c"), [])

    def test_route_to_retired_skill(self):
        make_skill(self.root, "router", body="Engine side: `old-skill`. Sibling: `live-skill`.\n")
        v = self.lint("router", live={"router", "live-skill"}, retired={"old-skill"})
        self.assertEqual(rules(v), ["route"])


class FrameworkTests(Base):
    def test_a_selftest_harness_counts_as_a_test(self):
        make_skill(self.root, "harness", files={"scripts/run.py": "# --help\n",
                                                "scripts/selftest.py": "y\n" * 1500})
        self.assertEqual(self.lint("harness"), [])

    def test_package_marker_and_code_outside_scripts(self):
        make_skill(self.root, "fw", files={
            "rigs/a.py": "x\n", "rigs/b.mjs": "x\n", "gpu/package.json": "{}",
            "tests/test_a.py": "x\n", "assets/example.py": "x\n",
        })
        v = self.lint("fw")
        self.assertEqual(rules(v), ["code-location", "package"])
        loc = [x for x in v if x.rule == "code-location"][0]
        self.assertEqual(loc.measure, 2)

    def test_vendored_dependencies(self):
        make_skill(self.root, "vend", files={"gpu/node_modules/playwright": "../x"})
        self.assertIn("vendored", rules(self.lint("vend")))

    def test_scripts_need_help(self):
        make_skill(self.root, "nohelp", files={"scripts/run.py": "# --selftest\nprint(1)\n",
                                               "scripts/ok.py": "import argparse\n"})
        v = self.lint("nohelp")
        self.assertEqual(rules(v), ["help"])
        self.assertEqual(v[0].measure, 1)

    def test_modules_of_a_program_need_no_help(self):
        make_skill(self.root, "program", files={
            "scripts/run.py": "import argparse\nimport core as c\nfrom plans import load\n",
            "scripts/core.py": "x = 1\n", "scripts/plans.py": "import json, core\n",
            "scripts/cli.mjs": "// --help\nimport { a } from './lib.mjs';\n",
            "scripts/lib.mjs": "export const a = 1;\n", "tests/test_run.py": "x\n"})
        self.assertEqual(self.lint("program"), [])

    def test_script_that_only_a_test_or_itself_names_still_needs_help(self):
        make_skill(self.root, "loose", files={
            "scripts/run.py": "import argparse\n# import other\n",
            "scripts/other.py": "import other\n", "scripts/test_other.py": "import other\n"})
        v = self.lint("loose")
        self.assertEqual(rules(v), ["help"])
        self.assertIn("other.py", v[0].message)

    def test_module_that_is_also_run_directly_needs_help(self):
        make_skill(self.root, "both", files={
            "scripts/run.py": "import argparse\nimport core\n",
            "scripts/core.py": "if __name__ == '__main__':\n    print(1)\n",
            "tests/test_run.py": "x\n"})
        self.assertEqual(rules(self.lint("both")), ["help"])

    def test_scripts_that_only_import_each_other_have_no_entry_point(self):
        make_skill(self.root, "cycle", files={
            "scripts/a.py": "import b\n", "scripts/b.py": "import a\n", "tests/test_a.py": "x\n"})
        self.assertEqual(rules(self.lint("cycle")), ["help"])


class RouteWordTests(Base):
    def test_retired_name_in_bold_or_path_is_a_route(self):
        for body in ("- **old-skill** owns the frame budget.\n",
                     "see old-skill/references/X.md\n", "see [it](../old-skill/SKILL.md)\n"):
            with self.subTest(body=body):
                make_skill(self.root, "r", body=body)
                v = self.lint("r", live={"r"}, retired={"old-skill"})
                self.assertEqual([x for x in rules(v) if x != "link"], ["route"])
                import shutil; shutil.rmtree(self.root / "r")

    def test_longer_live_name_and_archive_path_are_not_routes(self):
        make_skill(self.root, "r", body="Use old-skill-two here. Source: `obsolete/old-skill/x.md`.\n"
                                        "A broker gives old-skill, buffering and audit.\n"
                                        "Run a 100k old-skill/fan-in stress test.\n")
        self.assertEqual(self.lint("r", live={"r", "old-skill-two"}, retired={"old-skill"}), [])


class UserInvokedTests(Base):
    FM = ("---\nname: {n}\ndescription: {d}\ndisable-model-invocation: true\n---\n")
    YAML = "policy:\n  allow_implicit_invocation: false\n"

    def test_needs_description_sentence_and_codex_policy(self):
        make_skill(self.root, "u1", fm=self.FM.format(n="u1", d="Does a thing."))
        self.assertEqual(rules(self.lint("u1")), ["user-invoked"])
        make_skill(self.root, "u2", fm=self.FM.format(n="u2", d="User-invoked only. Does a thing."))
        self.assertEqual(rules(self.lint("u2")), ["user-invoked"])
        make_skill(self.root, "u3", fm=self.FM.format(n="u3", d="User-invoked only. Does a thing."),
                   files={"agents/openai.yaml": self.YAML})
        self.assertEqual(self.lint("u3"), [])


class WordingTests(Base):
    def test_vague_phrases_and_shouting_are_counted_outside_code(self):
        body = ("Follow best practices where appropriate.\n"
                "You MUST validate. NEVER skip it.\n"
                "Handle errors properly, etc.\n"
                "```\nMUST best practice\n```\n`as needed`\n"
                "A JSON API is fine. The system SHALL log it.\n")
        make_skill(self.root, "w", body=body)
        v = self.lint("w")
        self.assertEqual(rules(v), ["wording"])
        self.assertEqual(v[0].measure, 6)


class ReadmeTests(unittest.TestCase):
    def test_each_skill_needs_row_install_line_and_layout_entry(self):
        readme = ("| [`a`](a/) | x |\n| [`b`](b/) | x |\n"
                  "npx skills add github:alexanderpino/skills/a\n"
                  "├── a/      # skill\n")
        v = ls.readme_violations(readme, ["a", "b"])
        self.assertEqual([(x.key, x.measure) for x in v], [("readme:b", 2)])


class BaselineTests(unittest.TestCase):
    V = ls.Violation

    def test_known_violation_at_same_or_lower_measure_passes(self):
        base = {"skill-size:a/SKILL.md": 600}
        fails, fixed = ls.compare([self.V("skill-size", "skill-size:a/SKILL.md", 590, "")], base)
        self.assertEqual((fails, fixed), ([], []))

    def test_grown_or_new_violation_fails_and_gone_one_is_reported(self):
        base = {"skill-size:a/SKILL.md": 600, "evals:b": 1}
        fails, fixed = ls.compare([self.V("skill-size", "skill-size:a/SKILL.md", 650, ""),
                                   self.V("link", "link:a/SKILL.md:x.md", 1, "")], base)
        self.assertEqual(sorted(f.key for f in fails), ["link:a/SKILL.md:x.md", "skill-size:a/SKILL.md"])
        self.assertEqual(fixed, ["evals:b"])


class MainTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        make_skill(self.root, "tracked", evals=False)
        (self.root / "README.md").write_text(
            "| [`tracked`](tracked/) |\nnpx skills add github:alexanderpino/skills/tracked\n"
            "└── tracked/\n", encoding="utf-8")
        make_skill(self.root, "untracked-wip", fm="---\nname bad\n---\n")
        make_skill(self.root / "obsolete", "old-skill")
        subprocess.run(["git", "-C", str(self.root), "add", "tracked", "obsolete"], check=True)
        self.baseline = self.root / "tools" / "lint_skills_baseline.json"

    def tearDown(self):
        self._tmp.cleanup()

    def run_main(self, *args):
        return ls.main(["--root", str(self.root), "--baseline", str(self.baseline), *args])

    def test_only_tracked_live_skills_are_linted(self):
        self.assertEqual(sorted(ls.discover(self.root)), ["tracked"])
        self.assertEqual(ls.retired_names(self.root), {"old-skill"})

    def test_missing_readme_entries_fail(self):
        (self.root / "README.md").write_text("nothing\n", encoding="utf-8")
        self.assertEqual(self.run_main("--write-baseline"), 0)
        self.assertIn("readme:tracked", json.loads(self.baseline.read_text(encoding="utf-8")))

    def test_new_violation_fails_until_baselined(self):
        self.assertEqual(self.run_main(), 1)
        self.assertEqual(self.run_main("--write-baseline"), 0)
        self.assertEqual(json.loads(self.baseline.read_text(encoding="utf-8")), {"evals:tracked": 1})
        self.assertEqual(self.run_main(), 0)


if __name__ == "__main__":
    unittest.main()
