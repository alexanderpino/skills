"""Tests for check_spec.py. Run from the skill folder: python3 -m unittest scripts/test_check_spec.py"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_spec as cs  # noqa: E402

GOOD_FEATURE = """Feature: Free shipping
  Rule: Orders above the threshold ship free
    Scenario Outline: Shipping fee at the threshold
      Given a basket whose discounted item total is <total>
      When the customer checks out
      Then the shipping fee is <fee>
      Examples:
        | total | fee  |
        | 49.99 | 4.95 |
        | 50.01 | 0.00 |
"""

GOOD_DELTA = """## ADDED Requirements

### Requirement: Lockout after failed logins
The system SHALL lock an account for 15 minutes after 5 failed logins in 10 minutes.

#### Scenario: Fifth failure locks
- **WHEN** a user fails to log in for the 5th time within 10 minutes
- **THEN** the account is locked for 15 minutes
"""


def gherkin(text, path="x.feature"):
    return cs.check_gherkin(path, text)


class GherkinTests(unittest.TestCase):
    def test_good_feature_and_markdown_fence(self):
        self.assertEqual(gherkin(GOOD_FEATURE), [])
        self.assertEqual(gherkin("Intro\n\n```gherkin\n" + GOOD_FEATURE + "```\n", "a.md"), [])

    def test_markdown_without_fence(self):
        self.assertEqual(gherkin("no gherkin here", "a.md"), ["no ```gherkin fence found"])

    def test_tags_and_comments_may_precede_feature(self):
        self.assertEqual(gherkin("@billing\n# owner: payments\n" + GOOD_FEATURE), [])

    def test_feature_must_come_first(self):
        self.assertIn("first keyword line is not 'Feature:'", gherkin("Scenario: x\n  Given y\n")[0])

    def test_step_outside_scenario(self):
        text = "Feature: x\n  Rule: r\n    Given a step under a rule\n"
        self.assertTrue(any("step outside" in p for p in gherkin(text)))

    def test_placeholder_needs_column_and_scenarios_synonym_counts(self):
        missing = GOOD_FEATURE.replace("| total | fee  |", "| total | cost |")
        self.assertEqual(gherkin(missing), ["placeholder <fee> has no Examples column"])
        self.assertEqual(gherkin(GOOD_FEATURE.replace("Examples:", "Scenarios:")), [])

    def test_comparison_is_not_a_placeholder(self):
        text = "Feature: x\n  Scenario Outline: y\n    Given total <= 10 and <n>\n    Then ok\n" \
               "    Examples:\n      | n |\n      | 1 |\n"
        self.assertEqual(gherkin(text), [])

    def test_non_english_reports_mixed_english_and_says_what_it_skipped(self):
        text = "# language: de\nFunktionalität: X\n  Szenario: Y\n    Angenommen a\n    Given b\n"
        problems = gherkin(text)
        self.assertTrue(any("English keyword" in p and "Given b" in p for p in problems))
        self.assertTrue(any(p.startswith("note:") for p in problems))

    def test_proposed_markers_are_counted(self):
        text = GOOD_FEATURE.replace("4.95 |", "4.95 [proposed] |")
        self.assertEqual(gherkin(text), ["1 [proposed] marker(s) left: a draft, not a final spec"])


class DeltaTests(unittest.TestCase):
    def test_good_delta(self):
        self.assertEqual(cs.check_delta("d.md", GOOD_DELTA), [])

    def test_out_of_delta_sections_but_not_ordinary_words(self):
        self.assertTrue(cs.check_delta("d.md", GOOD_DELTA + "\n**Out of Scope:** refunds\n"))
        self.assertTrue(cs.check_delta("d.md", GOOD_DELTA + "\n### Open Questions\n- x\n"))
        glossary_page = GOOD_DELTA.replace("lock an account", "show the glossary page")
        self.assertEqual(cs.check_delta("d.md", glossary_page), [])

    def test_unbolded_step_fence_and_missing_shall(self):
        self.assertTrue(any("bold" in p for p in
                            cs.check_delta("d.md", GOOD_DELTA.replace("- **WHEN**", "- When"))))
        self.assertTrue(any("code fence" in p for p in
                            cs.check_delta("d.md", GOOD_DELTA + "```\n- **WHEN** x\n```\n")))
        self.assertTrue(any("no SHALL" in p for p in
                            cs.check_delta("d.md", GOOD_DELTA.replace("SHALL", "should"))))

    def test_short_purpose_and_markers(self):
        self.assertTrue(any("Purpose" in p for p in
                            cs.check_delta("d.md", "## Purpose\nShort.\n\n" + GOOD_DELTA)))
        self.assertTrue(any("[proposed]" in p for p in
                            cs.check_delta("d.md", GOOD_DELTA.replace("after 5 failed", "after 5 [proposed] failed"))))


class CommandLineTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(HERE / "check_spec.py"), *args],
                              capture_output=True, text=True, encoding="utf-8")

    def test_help_exits_zero(self):
        r = self.run_cli("--help")
        self.assertEqual(r.returncode, 0)
        self.assertIn("check_spec.py gherkin", r.stdout)

    def test_usage_error_and_missing_file_exit_two(self):
        self.assertEqual(self.run_cli("nonsense").returncode, 2)
        r = self.run_cli("delta", "no/such/file.md")
        self.assertEqual(r.returncode, 2)
        self.assertIn("cannot read", r.stdout + r.stderr)

    def test_pass_fail_and_bom(self):
        with tempfile.TemporaryDirectory() as d:
            good, bad = Path(d, "good.feature"), Path(d, "bad.feature")
            good.write_bytes(b"\xef\xbb\xbf" + GOOD_FEATURE.encode("utf-8"))
            bad.write_text("Scenario: x\n", encoding="utf-8")
            r = self.run_cli("gherkin", str(good))
            self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"))
            self.assertEqual(self.run_cli("gherkin", str(bad)).returncode, 1)


if __name__ == "__main__":
    unittest.main()
