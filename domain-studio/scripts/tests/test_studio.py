"""Tests for studio.py. Run: py -3 -m unittest discover -s scripts/tests (python3 off Windows)

Every lint and validate rule is seen red on a mutation that names it and green
on the unmutated tree: a guard never seen to fail is not known to be a guard.
"""
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent.parent
sys.path.insert(0, str(HERE.parent))
import studio  # noqa: E402

FIXTURE = SKILL / "assets" / "examples" / "firmware.studio.toml"
BASH = shutil.which("bash")


def run(root, *args):
    out = io.StringIO()
    with redirect_stdout(out):
        code = studio.main([*args, "--root", str(root)])
    return code, out.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".studio").mkdir()
        self.spec = self.root / ".studio" / "studio.toml"
        self.spec.write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")

    def tearDown(self):
        self.tmp.cleanup()

    def edit_spec(self, old, new, count=1):
        text = self.spec.read_text(encoding="utf-8")
        self.assertIn(old, text)
        self.spec.write_text(text.replace(old, new, count), encoding="utf-8", newline="\n")

    def author_all(self):
        """Replace every stub with a body that satisfies the contract."""
        spec = studio.load(self.root)
        for item in studio.plan(spec):
            p = self.root / item.path
            if not p.exists() or item.raw:
                if p.exists() and p.suffix in (".sh", ".py"):
                    p.write_text(p.read_text(encoding="utf-8").replace("# STUB", "# done"),
                                 encoding="utf-8", newline="\n")
                continue
            text = p.read_text(encoding="utf-8")
            text = re.sub(r"<!-- STUB[^>]*-->", "Authored. " + " ".join(item.must_mention), text)
            p.write_text(text, encoding="utf-8", newline="\n")


class Validate(Base):
    def test_fixture_is_valid(self):
        code, out = run(self.root, "validate")
        self.assertEqual(code, 0, out)
        self.assertIn("agents: 5 checked", out)

    def red(self, old, new, code_name):
        self.edit_spec(old, new)
        code, out = run(self.root, "validate")
        self.assertEqual(code, 1, out)
        self.assertIn(code_name, out)

    def test_unknown_reports_to(self):
        self.red('reports_to = "firmware-lead"', 'reports_to = "nobody"', "agent-reports-to")

    def test_reports_to_must_be_higher_tier(self):
        self.red('reports_to = "technical-director"', 'reports_to = "driver-engineer"', "agent-reports-to")

    def test_verdicts_need_not_assessed(self):
        self.red('verdicts = ["APPROVED", "NEEDS REVISION", "NOT ASSESSED"]',
                 'verdicts = ["APPROVED", "NEEDS REVISION"]', "verdict-not-assessed")

    def test_knob_default(self):
        self.red('default = "standard"', 'default = "heavy"', "knob-default")

    def test_duplicate_name(self):
        self.red('name = "driver-engineer"', 'name = "firmware-lead"', "duplicate")

    def test_unknown_placeholder(self):
        self.red('paths = ["{code_root}/drivers/**"]', 'paths = ["{src_root}/drivers/**"]', "placeholder")

    def test_bad_when(self):
        self.red('when = "board=esp32"', 'when = "board=avr"', "when")

    def test_role_needs_basis(self):
        self.red('basis = "source:docs/reference/roles/embedded-team.md"', 'basis = ""', "agent-basis")

    def test_unknown_model_tier(self):
        self.red('model_tier = "sonnet-medium"', 'model_tier = "tiny"', "agent-model-tier")

    def test_rule_needs_basis(self):
        self.red('returned."\nbasis = "user"', 'returned."\nbasis = ""', "basis")

    def test_pack_needs_owner(self):
        self.red('owner = "driver-engineer"\nbasis = "source:docs/reference/packs', 'owner = "nobody"\nbasis = "source:docs/reference/packs', "owner")

    def test_skill_pack_set_must_exist(self):
        self.red('packs = ["sensors"]', 'packs = ["boards"]', "skill-ref")

    def test_script_used_by_must_exist(self):
        self.red('used_by = ["design-review"]', 'used_by = ["nothing"]', "script-ref")

    def test_doc_name_reserved(self):
        self.red('name = "power-budget-practice"', 'name = "roster"', "doc-reserved")

    def test_zero_agents_is_not_a_pass(self):
        text = self.spec.read_text(encoding="utf-8")
        text = re.sub(r"\[\[agent\]\].*?(?=\[\[area\]\])", "", text, flags=re.S)
        self.spec.write_text(text, encoding="utf-8", newline="\n")
        code, out = run(self.root, "validate")
        self.assertEqual(code, 1)
        self.assertIn("agents: NOT CHECKED", out)


class Coverage(Base):
    def test_fixture_observations(self):
        code, out = run(self.root, "coverage")
        self.assertEqual(code, 0)
        self.assertIn("phase-no-gate", out)       # build has no exit gate
        self.assertNotIn("gate-unused", out)

    def test_gate_unused(self):
        self.edit_spec('gates = ["design-gate"]', "gates = []")
        self.assertIn("gate-unused", run(self.root, "coverage")[1])

    def test_path_outside_area(self):
        self.edit_spec('path = "design/*.md"', 'path = "notes/*.md"')
        self.assertIn("outside-area", run(self.root, "coverage")[1])

    def test_artefact_never_reviewed(self):
        self.edit_spec('consumes = ["design-doc"]', "consumes = []")
        self.assertIn("artefact-unreviewed", run(self.root, "coverage")[1])

    def test_pack_set_unused(self):
        self.edit_spec('packs = ["sensors"]\n', "")
        self.assertIn("pack-unused", run(self.root, "coverage")[1])

    def test_script_unused(self):
        self.edit_spec('used_by = ["design-review"]', "used_by = []")
        self.assertIn("script-unused", run(self.root, "coverage")[1])

    def test_content_unsourced(self):
        out = run(self.root, "coverage")[1]
        self.assertIn("content-unsourced", out)
        self.assertIn("power-budget-practice", out)

    def test_role_basis_model_is_listed(self):
        out = run(self.root, "coverage")[1]
        self.assertIn("role-unsourced", out)
        self.assertIn("driver-engineer", out)


class Scaffold(Base):
    def test_creates_the_tree(self):
        code, out = run(self.root, "scaffold")
        self.assertEqual(code, 0, out)
        for rel in ("AGENTS.md", "CLAUDE.md", "project.toml", ".claude/settings.json",
                    ".claude/agents/driver-engineer.md", ".claude/rules/driver-code.md",
                    ".claude/skills/design-review/SKILL.md", ".claude/docs/gates/design-gate.md",
                    ".claude/docs/templates/design-doc.md", ".claude/docs/roster.md",
                    ".claude/hooks/session-start.sh", ".claude/hooks/validate-build.sh",
                    ".claude/studio/protected.tsv", ".claude/packs/sensors/barometric-pressure.md",
                    ".claude/docs/power-budget-practice.md", ".claude/docs/library.md",
                    ".claude/scripts/build-status.sh", ".claude/scripts/tests/test_build-status.sh"):
            self.assertTrue((self.root / rel).exists(), rel)
        rule = (self.root / ".claude/rules/driver-code.md").read_text(encoding="utf-8")
        self.assertIn('"firmware/drivers/**"', rule)   # expanded for both boards
        self.assertIn('"src/drivers/**"', rule)
        agent = (self.root / ".claude/agents/driver-engineer.md").read_text(encoding="utf-8")
        self.assertIn("model: sonnet", agent)
        self.assertIn("maxTurns: 20", agent)
        roster = (self.root / ".claude/docs/roster.md").read_text(encoding="utf-8")
        self.assertIn("Hardware Test Technician", roster)
        self.assertIn("@AGENTS.md", (self.root / "CLAUDE.md").read_text(encoding="utf-8"))
        skill = (self.root / ".claude/skills/design-doc/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("disable-model-invocation: true", skill)

    def test_second_run_changes_nothing(self):
        run(self.root, "scaffold")
        code, out = run(self.root, "scaffold")
        self.assertEqual(code, 0)
        self.assertIn("created 0", out)
        self.assertIn("updated 0", out)

    def test_spec_change_keeps_the_body(self):
        run(self.root, "scaffold")
        p = self.root / ".claude/agents/driver-engineer.md"
        p.write_text(p.read_text(encoding="utf-8") + "\nMy own paragraph.\n", encoding="utf-8", newline="\n")
        self.edit_spec('model_tier = "sonnet-medium"\ntools = ["Read", "Glob", "Grep", "Write", "Edit", "Bash"]\nmax_turns',
                       'model_tier = "opus-high"\ntools = ["Read", "Glob", "Grep", "Write", "Edit", "Bash"]\nmax_turns')
        run(self.root, "scaffold")
        text = p.read_text(encoding="utf-8")
        self.assertIn("model: opus", text)
        self.assertIn("My own paragraph.", text)

    def test_hand_edited_raw_file_is_left(self):
        run(self.root, "scaffold")
        p = self.root / ".claude/settings.json"
        p.write_text(p.read_text(encoding="utf-8") + "\n", encoding="utf-8", newline="\n")
        before = p.read_text(encoding="utf-8")
        self.edit_spec('name = "validate-build"', 'name = "validate-driver"')
        code, out = run(self.root, "scaffold")
        self.assertIn("left .claude/settings.json", out)
        self.assertEqual(before, p.read_text(encoding="utf-8"))

    def test_existing_claude_md_is_not_touched(self):
        (self.root / "CLAUDE.md").write_text("# mine\n", encoding="utf-8")
        code, out = run(self.root, "scaffold")
        self.assertEqual((self.root / "CLAUDE.md").read_text(encoding="utf-8"), "# mine\n")
        self.assertIn("CLAUDE.md", out)

    def test_existing_claude_md_note_is_a_left_line(self):
        (self.root / "CLAUDE.md").write_text("# mine\n", encoding="utf-8")
        code, out = run(self.root, "scaffold")
        self.assertRegex(out, r"(?m)^left CLAUDE\.md: .*@AGENTS\.md")

    def test_guard_covers_bash(self):
        run(self.root, "scaffold")
        settings = json.loads((self.root / ".claude/settings.json").read_text(encoding="utf-8"))
        matchers = [e.get("matcher") for e in settings["hooks"]["PreToolUse"]
                    if "guard-write.sh" in json.dumps(e)]
        self.assertEqual(matchers, ["Write|Edit|Bash"])

    def test_init_writes_only_the_spec(self):
        empty = Path(self.tmp.name) / "fresh"
        empty.mkdir()
        code, out = run(empty, "init")
        self.assertEqual(code, 0, out)
        self.assertTrue((empty / ".studio/studio.toml").exists())
        self.assertFalse((empty / ".studio/studio.py").exists())
        self.assertFalse((empty / ".studio/kernel").exists())
        code, out = run(empty, "init")           # never overwrites a spec
        self.assertIn("exists", out)


class Lint(Base):
    def setUp(self):
        super().setUp()
        run(self.root, "scaffold")

    def lint(self, *extra):
        return run(self.root, "lint", *extra)

    def test_fresh_scaffold_reports_stubs(self):
        code, out = self.lint()
        self.assertEqual(code, 1)
        self.assertIn("stub", out)

    def test_allow_stubs_passes_fresh_scaffold(self):
        code, out = self.lint("--allow-stubs")
        self.assertEqual(code, 0, out)

    def test_authored_tree_is_green(self):
        self.author_all()
        code, out = self.lint()
        self.assertEqual(code, 0, out)
        self.assertIn("agents: 5 checked", out)

    def red(self, rel, old, new, code_name):
        self.author_all()
        p = self.root / rel
        text = p.read_text(encoding="utf-8")
        self.assertIn(old, text)
        p.write_text(text.replace(old, new), encoding="utf-8", newline="\n")
        code, out = self.lint()
        self.assertEqual(code, 1, out)
        self.assertIn(code_name, out)

    def test_missing_verdict(self):
        self.red(".claude/skills/design-review/SKILL.md", "NEEDS REVISION", "needs work", "mention")

    def test_missing_agent_mention(self):
        self.red(".claude/skills/design-review/SKILL.md", "firmware-lead", "someone", "mention")

    def test_missing_script_mention(self):
        self.red(".claude/skills/design-review/SKILL.md", "build-status", "the build", "mention")

    def test_missing_pack_mention(self):
        self.red(".claude/skills/design-doc/SKILL.md", "sensors", "parts", "mention")

    def test_script_stub_is_reported(self):
        self.author_all()
        p = self.root / ".claude/scripts/build-status.sh"
        p.write_text(p.read_text(encoding="utf-8") + "# STUB: again\n", encoding="utf-8", newline="\n")
        code, out = self.lint()
        self.assertEqual(code, 1)
        self.assertIn(".claude/scripts/build-status.sh: still a stub", out)

    def test_frontmatter_drift(self):
        self.red(".claude/agents/driver-engineer.md", "model: sonnet", "model: haiku", "drift")

    def test_block_drift(self):
        self.red(".claude/docs/roster.md", "driver-engineer", "driver-engineeer", "drift")

    def test_dangling_hook(self):
        self.author_all()
        (self.root / ".claude/hooks/validate-build.sh").unlink()
        code, out = self.lint()
        self.assertEqual(code, 1)
        self.assertIn("missing", out)

    def test_orphan_agent(self):
        self.author_all()
        (self.root / ".claude/agents/ghost.md").write_text("---\nname: ghost\n---\n", encoding="utf-8")
        code, out = self.lint()
        self.assertIn("orphan", out)

    def test_index_budget(self):
        self.author_all()
        p = self.root / "AGENTS.md"
        p.write_text(p.read_text(encoding="utf-8") + "x" * 21000, encoding="utf-8", newline="\n")
        code, out = self.lint()
        self.assertEqual(code, 1)
        self.assertIn("index-budget", out)

    def test_claude_md_must_import_agents_md(self):
        self.red("CLAUDE.md", "@AGENTS.md", "AGENTS.md", "index-import")

    def test_status_counts_stubs(self):
        code, out = run(self.root, "status")
        self.assertEqual(code, 0)
        self.assertRegex(out, r"agent\s+0/5")


@unittest.skipUnless(BASH, "bash not found: hooks NOT CHECKED")
class Hooks(Base):
    def setUp(self):
        super().setUp()
        run(self.root, "scaffold")

    def hook(self, name, payload):
        return subprocess.run(
            [BASH, str(self.root / ".claude/hooks" / name)], input=json.dumps(payload),
            capture_output=True, text=True, cwd=self.root,
            env={**__import__("os").environ, "CLAUDE_PROJECT_DIR": str(self.root).replace("\\", "/")})

    def guard(self, tool_input):
        return self.hook("guard-write.sh", {"tool_input": tool_input})

    def test_guard_write_denies_protected_path(self):
        r = self.guard({"file_path": ".claude/studio/protected.tsv"})
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("change the spec", r.stderr)

    def test_guard_write_denies_absolute_windows_path(self):
        path = str(self.root / ".claude" / "studio" / "x.tsv")
        r = self.guard({"file_path": path})
        self.assertEqual(r.returncode, 2, r.stderr)

    def test_guard_write_allows_other_paths(self):
        r = self.guard({"file_path": "firmware/drivers/bme280.c"})
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_guard_bash_denies_writes_to_protected_paths(self):
        for cmd in ('echo x > .claude/settings.json',
                    'echo x >>.claude/studio/protected.tsv',
                    'cat a | tee -a "./.claude/settings.json"',
                    'cp /tmp/s.json .claude/settings.json',
                    'mv -f new.tsv .claude/studio/protected.tsv',
                    "sed -i 's/a/b/' .claude/settings.json",
                    'cd . && printf x 2>&1 > .claude/settings.json'):
            with self.subTest(cmd=cmd):
                r = self.guard({"command": cmd})
                self.assertEqual(r.returncode, 2, r.stderr)

    def test_guard_bash_allows_reads_and_other_writes(self):
        for cmd in ('cat .claude/settings.json',
                    'cp .claude/settings.json /tmp/backup.json',
                    'grep deny .claude/settings.json > out.txt',
                    'sed -n 1p .claude/settings.json',
                    'ls 2>&1 >/dev/null'):
            with self.subTest(cmd=cmd):
                r = self.guard({"command": cmd})
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_session_start_prints_settings_and_checkpoint(self):
        cp = self.root / ".studio/session/active.md"
        cp.write_text("Working on the BME280 driver.\n", encoding="utf-8")
        r = self.hook("session-start.sh", {"source": "compact"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Weather Station Firmware", r.stdout)
        self.assertIn("board", r.stdout)
        self.assertIn("BME280", r.stdout)

    def test_log_agent_appends(self):
        self.hook("log-agent.sh", {"hook_event_name": "SubagentStart", "agent_type": "driver-engineer"})
        log = (self.root / ".studio/session/agents.log").read_text(encoding="utf-8")
        self.assertIn("driver-engineer", log)


if __name__ == "__main__":
    unittest.main()
