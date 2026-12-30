# /// script
# requires-python = ">=3.10"
# dependencies = ["PyYAML==6.0.5"]
# ///
"""Tests for task groups, markers and changes to the plan.    uv run --script tests/test_tasks.py"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import plans as pl  # noqa: E402

PLAN = """# Tasks

## 1. Parser

- [x] 1.1 Read a line
- [ ] 1.2 Read a file

## Notes

No tasks here.

## 2. Speed

- [ ] 2.1 Make it fast
- [ ] 2.2 [loop:bench] Compare with the previous version
- [ ] 2.3 [person] Look at the result
- [ ] 2.4 Explain in the guide what [person] means
"""


class GroupTests(unittest.TestCase):
    def test_groups_are_headings_with_tasks(self):
        t = pl.read_tasks(PLAN)
        self.assertEqual(t.groups, ["1. Parser", "2. Speed"])
        self.assertEqual(t.current(), 0)
        self.assertEqual([x.id for x in t.open_in(0)], ["1.2"])
        self.assertEqual([x.id for x in t.open_in(1)], ["2.1", "2.4"], "marked tasks are not for the builder")
        self.assertEqual([(x.id, x.loop, x.person) for x in t.marked()], [("2.2", "bench", False), ("2.3", None, True)])

    def test_group_with_only_marked_tasks_needs_no_builder(self):
        t = pl.read_tasks("## 1. A\n- [x] 1.1 a\n## 2. B\n- [ ] 2.1 [person] look\n")
        self.assertIsNone(t.current())

    def test_list_without_headings_is_one_group(self):
        t = pl.read_tasks("- [ ] a\n- [ ] [person] b\n### Detail\n- [ ] c\n")
        self.assertEqual(t.groups, [""])
        self.assertEqual([x.id for x in t.tasks], ["line-1", "line-2", "line-4"])
        self.assertTrue(t.tasks[1].person)

    def test_shared_checklist_gives_only_its_own_section(self):
        text = "# R\n## One\n- [ ] a\n### Sub\n- [ ] b\n## Two\n- [ ] c\n"
        self.assertEqual([x.text for x in pl.read_tasks(text, "One").tasks], ["a", "b"])
        t = pl.read_tasks(text, "Two")
        self.assertEqual(([x.text for x in t.tasks], t.groups, t.tasks[0].line), (["c"], ["Two"], 6))
        self.assertEqual(pl.read_tasks(text, "Gone").tasks, [])

    def test_spec_kit_line(self):
        t = pl.read_tasks("- [ ] T001 [loop:bench] [P] [US1] x\n- [ ] T002 [P] [person] y\n").tasks
        self.assertEqual([(x.id, x.loop, x.marked) for x in t], [("T001", "bench", True), ("T002", None, False)])

    def test_unknown_and_unreadable_markers_are_named(self):
        t = pl.read_tasks("- [ ] 1.1 [loop:deploy] x\n- [ ] 1.2 [loop: bench] y\n- [ ] 1.3 [Person] z\n- [ ] 1.4 [loop:bench] ok\n")
        problems = t.unknown_commands({"bench"})
        self.assertEqual([p.split(":")[0] for p in problems], ["task 1.1", "task 1.2", "task 1.3"])
        self.assertIn("task_commands.deploy", problems[0])


class ChangeTests(unittest.TestCase):
    def bad(self, old, new, group=0, section=None, plan=PLAN):
        self.assertIn(old, plan)
        return pl.forbidden_changes(plan, plan.replace(old, new), group, section)

    def test_ticks_of_the_own_group_are_fine(self):
        self.assertEqual(self.bad("[ ] 1.2", "[x] 1.2"), [])
        self.assertEqual(pl.forbidden_changes(PLAN, PLAN.replace("\n", "\r\n").replace("[ ] 1.2", "[X] 1.2"), 0), [])

    def test_everything_else_is_named(self):
        for old, new, group, word in (
                ("[ ] 2.1", "[x] 2.1", 0, "2.1"), ("[x] 1.1", "[ ] 1.1", 0, "1.1"), ("[ ] 2.2", "[x] 2.2", 1, "2.2"),
                ("[ ] 2.3", "[x] 2.3", 1, "2.3"), ("- [ ] 1.2 Read a file\n", "", 0, "1.2 Read a file"),
                ("Read a file", "Read half a file", 0, "half"), ("[ ] 1.2", "[x] 1.2", None, "1.2")):
            self.assertIn(word, " ".join(self.bad(old, new, group)), (old, new))
        self.assertTrue(self.bad("No tasks here.", "Skip group 2."))
        moved = PLAN.replace("- [ ] 2.1 Make it fast\n", "").replace("## Notes", "- [ ] 2.1 Make it fast\n\n## Notes")
        self.assertTrue(pl.forbidden_changes(PLAN, moved, 0))

    def test_section_of_a_shared_checklist(self):
        text = "## One\n- [ ] a\n## Two\n- [ ] c\n"
        self.assertEqual(self.bad("[ ] a", "[x] a", 0, "One", text), [])
        self.assertTrue(self.bad("[ ] c", "[x] c", 0, "One", text))

    def test_corrected_plan_keeps_ticks_of_unchanged_tasks(self):
        corrected = "## 1. Parser\n- [ ] 1.1 Read a line\n- [ ] 1.2 Read two files\n"
        worked = PLAN.replace("[ ] 1.2", "[x] 1.2")
        self.assertEqual(pl.keep_ticks(corrected, worked), corrected.replace("[ ] 1.1", "[x] 1.1"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
