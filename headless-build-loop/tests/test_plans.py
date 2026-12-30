# /// script
# requires-python = ">=3.10"
# dependencies = ["PyYAML==6.0.5"]
# ///
"""Tests for reading plans and putting them in order.    uv run --script tests/test_plans.py"""
from __future__ import annotations

import tempfile
import textwrap
import unittest
from pathlib import Path

from helpers import cf, pl

STORIES = textwrap.dedent("""\
    # Stories

    ## US-1 Adding numbers
    Als rekenaar wil ik twee getallen optellen zodat ik sneller reken.

    Acceptatiecriteria:
    - add(2, 3) returns 5
    - Given empty input When adding Then 0 is returned

    Buiten scope:
    - subtraction
    """)


class TestPlans(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, rel, text):
        f = self.p / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(textwrap.dedent(text), encoding="utf-8")

    def cfg(self, plans, roadmap=None):
        return cf.merge(cf.DEFAULTS, {"plans": plans, "roadmap": roadmap or {}})

    def test_markdown_stories(self):
        self.write("s.md", STORIES + textwrap.dedent("""
            ## US-2 Subtract
            As a user I want to subtract.
            Depends on: US-1

            ### Acceptance criteria
            - sub(3, 2) returns 1
            ### Must not
            - change add()
            """))
        items = pl.discover(self.p, self.cfg([{"type": "stories", "file": "s.md"}]))
        us1, us2 = items
        self.assertEqual(us1.id, "story/US-1")
        self.assertIn("Als rekenaar", us1.body)
        self.assertEqual(us1.acceptance[0], "add(2, 3) returns 5")
        self.assertTrue(any(a.startswith("Given") for a in us1.acceptance))
        self.assertEqual(us1.constraints, ["subtraction"])
        self.assertEqual(us2.depends_on, ["US-1"])
        self.assertEqual(us2.constraints, ["change add()"])
        self.assertTrue(us1.needs_prepare(self.p))

    def test_yaml_stories(self):
        self.write("s.yaml", """\
            stories:
              - id: S-1
                as_a: tester
                i_want: yaml
                so_that: it parses
                acceptance: [works]
                must_not: [crash]
                out_of_scope: [xml]
            """)
        (it,) = pl.discover(self.p, self.cfg([{"type": "stories", "file": "s.yaml"}]))
        self.assertEqual(it.acceptance, ["works"])
        self.assertEqual(it.constraints, ["crash", "Out of scope: xml"])
        self.assertIn("As a tester", it.body)

    def test_openspec_speckit_checklist_and_order(self):
        self.write("openspec/changes/b-change/tasks.md", "## 1. X\n- [ ] 1.1 a\n- [x] 1.2 b\n")
        self.write("openspec/changes/b-change/specs/cap/spec.md", "# cap\n")
        self.write("openspec/changes/archive/2026-01-01-old/tasks.md", "- [x] old\n")
        self.write("specs/001-login/spec.md", "# Login\n")
        self.write("specs/001-login/checklists/req.md", "- [ ] unclear\n")
        self.write("specs/002-done/spec.md", "# Done\n")
        self.write("specs/002-done/tasks.md", "- [x] T001 [P] [US1] thing in src/a.py\n")
        self.write("ROADMAP.md", "# R\n## Phase one\n- [ ] a\n## Notes\ntext\n## Phase two\n- [x] b\n")
        cfg = self.cfg([{"type": "openspec"}, {"type": "speckit"}, {"type": "checklist", "file": "ROADMAP.md"}],
                       {"order": ["phase-two"], "depends_on": {"b-change": ["001-login"]}})
        items = pl.order(pl.discover(self.p, cfg), cfg["roadmap"])
        ids = [i.id for i in items]
        self.assertNotIn("openspec/2026-01-01-old", " ".join(ids))
        self.assertLess(ids.index("speckit/001-login"), ids.index("openspec/b-change"))
        self.assertLess(ids.index("checklist/phase-one"), ids.index("checklist/phase-two"),
                        "sequential checklist sections keep their order despite roadmap.order")
        by = {i.id: i for i in items}
        self.assertEqual(pl.task_status(self.p, by["openspec/b-change"])[:2], (1, 2))
        self.assertIn("openspec/changes/b-change/specs/cap/spec.md", by["openspec/b-change"].context_files)
        self.assertTrue(by["speckit/001-login"].needs_prepare(self.p))
        self.assertIn("specs/001-login/plan.md", by["speckit/001-login"].prepare_outputs)
        self.assertTrue(by["speckit/001-login"].notes)
        self.assertEqual(pl.task_status(self.p, by["checklist/phase-two"])[:2], (1, 1))
        self.assertNotIn("checklist/notes", ids)

    def test_cycle_and_finished_dependency(self):
        self.write("a.md", "## A-1 x\nDepends on: A-2\n## A-2 y\nDepends on: A-1\n")
        cfg = self.cfg([{"type": "stories", "file": "a.md"}])
        with self.assertRaises(SystemExit):
            pl.order(pl.discover(self.p, cfg), {})
        self.write("b.md", "## B-1 x\nDepends on: gone-change\n")
        items = pl.discover(self.p, self.cfg([{"type": "stories", "file": "b.md"}]))
        out = pl.order(items, {}, finished={"openspec/gone-change"})
        self.assertEqual(out[0].depends_on, ["openspec/gone-change"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
