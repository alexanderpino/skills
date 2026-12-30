# /// script
# requires-python = ">=3.10"
# dependencies = ["PyYAML==6.0.5"]
# ///
"""Self-test for headless-build-loop. Runs fully offline with fake builder/critics.

    uv run --script tests/test_loop.py
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
FAKES = HERE / "fakes"
sys.path.insert(0, str(SCRIPTS))

import autoloop  # noqa: E402
import loopcore as lc  # noqa: E402
import plans as pl  # noqa: E402
import procs  # noqa: E402

PY = sys.executable
VALIDATOR = f"{PY} -B -c \"import sys; sys.path.insert(0, 'src'); import calc; assert calc.add(2, 3) == 5\""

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


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Path(self.tmp.name) / "proj"
        self.project.mkdir()
        self.fake = Path(self.tmp.name) / "fake"
        self.fake.mkdir()
        os.environ["FAKE_DIR"] = str(self.fake)
        os.environ["FAKE_MODE"] = "converge"

    def tearDown(self):
        self.tmp.cleanup()

    def config(self, **over) -> dict:
        cfg = {
            "plans": [{"type": "stories", "file": "stories.md"}],
            "builder": {"command": [PY, str(FAKES / "fake_claude.py")]},
            "permissions": {"write_paths": ["src/**"],
                            "commands": {"allow": ["python -m pytest*"]}},
            "advisors": [{"name": "arch", "when": ["plan", "stuck"],
                          "command": [PY, str(FAKES / "fake_critic.py"), "advisor"]}],
            "validators": [{"name": "tests", "run": VALIDATOR}],
            "critics": [{"name": "acceptance", "focus": "acceptance criteria",
                         "command": [PY, str(FAKES / "fake_critic.py"), "smart"]}],
            "rounds": {"max": 6, "stall_after": 2, "timeout_s": 120},
        }
        cfg.update(over)
        return cfg

    def write(self, rel: str, text: str):
        p = self.project / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def setup_project(self, cfg: dict, stories: str = STORIES):
        import yaml
        self.write("autoloop.yaml", yaml.safe_dump(cfg, sort_keys=False))
        self.write("stories.md", stories)

    def run_loop(self, *extra) -> int:
        return autoloop.main(["--project", str(self.project), "run", *extra])

    def state(self) -> dict:
        return json.loads((self.project / ".autoloop" / "state.json").read_text())

    def prompts(self) -> list[str]:
        files = sorted(self.fake.glob("prompt-*.txt"), key=lambda p: int(p.stem.split("-")[1]))
        return [p.read_text() for p in files]


class TestLoop(Base):
    def test_converges_through_prepare_validators_and_critics(self):
        self.setup_project(self.config())
        self.assertEqual(self.run_loop(), 0)
        st = self.state()["items"]["story/US-1"]
        self.assertEqual(st["status"], "done")
        self.assertEqual(st["prepare_rounds"], 1)
        self.assertEqual(st["rounds"], 3)
        p = self.prompts()
        self.assertIn("Phase: prepare", p[0])
        self.assertIn("ADVICE-MARKER", p[1], "plan advice reaches the first build round")
        self.assertIn("Validator failed: tests", p[2])
        self.assertIn("empty input not handled", p[3])
        self.assertIn("subtraction", p[1], "must-not list reaches the builder")
        critic_prompts = [x.read_text() for x in self.fake.glob("smart-*.txt")]
        self.assertEqual(len(critic_prompts), 2, "critics skipped while validators fail")
        for cp in critic_prompts:
            self.assertNotIn("BUILDER-SECRET-REASONING", cp, "critics are sealed from the builder")
            self.assertIn("add(2, 3) returns 5", cp, "critics see acceptance criteria")
        argv = json.loads((self.fake / "argv-2.json").read_text())
        for flag in ("-p", "--permission-prompt-tool", "--strict-mcp-config", "--mcp-config"):
            self.assertIn(flag, argv)
        self.assertIn("AskUserQuestion", argv[argv.index("--disallowedTools") + 1])
        self.assertIn("--resume", argv, "session resumed within an item")
        self.assertTrue((self.project / ".autoloop" / "REPORT.md").exists())

    def test_stall_consults_stuck_advisor_then_stops(self):
        os.environ["FAKE_MODE"] = "stall"
        self.setup_project(self.config())
        self.assertEqual(self.run_loop(), 1)
        st = self.state()["items"]["story/US-1"]
        self.assertEqual(st["status"], "stalled")
        self.assertEqual(st["rounds"], 4)
        journal = (self.project / ".autoloop" / "journal.jsonl").read_text()
        self.assertIn('"event": "stuck"', journal)
        advice = sorted(self.fake.glob("advisor-*.txt"), key=lambda p: int(p.stem.split("-")[1]))
        self.assertEqual(len(advice), 3, "plan (prepare), plan (build), stuck")
        self.assertIn("stuck", advice[-1].read_text())

    def test_unparseable_critic_blocks_instead_of_passing(self):
        cfg = self.config(critics=[{"name": "garbage", "focus": "x",
                                    "command": [PY, str(FAKES / "fake_critic.py"), "garbage"]}])
        self.setup_project(cfg)
        self.assertEqual(self.run_loop(), 1)
        st = self.state()["items"]["story/US-1"]
        self.assertNotEqual(st["status"], "done")
        self.assertIn("critic garbage unavailable", st["feedback"])

    def test_builder_errors_stop_item(self):
        os.environ["FAKE_MODE"] = "error"
        self.setup_project(self.config())
        self.run_loop()
        st = self.state()["items"]["story/US-1"]
        self.assertIn(st["status"], {"builder_error", "prepare_failed"})

    def test_answer_reaches_builder_and_is_consumed(self):
        self.setup_project(self.config())
        inbox = lc.Inbox(self.project)
        qid = inbox.add("question", "story/US-1", 0, "Integers only?", "yes")
        inbox.answer(qid, "floats too")
        self.run_loop()
        self.assertIn("floats too", self.prompts()[0])
        self.assertEqual(json.loads((self.project / ".autoloop/inbox" / f"{qid}.json").read_text())["status"],
                         "consumed")

    def test_openspec_verify_finalize_and_dependency_block(self):
        self.write("openspec/changes/add-calc/proposal.md", "# Add calculator\n")
        self.write("openspec/changes/add-calc/tasks.md", "## 1. Calc\n- [x] 1.1 add\n")
        self.write("openspec/changes/broken/proposal.md", "# Broken\n")
        self.write("openspec/changes/broken/tasks.md", "- [x] 1.1 nothing\n")
        self.write("src/calc.py", "def add(a, b):\n    return a + b\n")
        cfg = self.config(
            plans=[{"type": "openspec", "path": "openspec"}, {"type": "stories", "file": "stories.md"}],
            roadmap={"order": ["add-calc", "broken"], "depends_on": {"US-1": ["broken"]}},
            frameworks={"openspec": {
                "validate": f"{PY} -c \"import sys; sys.exit(1 if '{{name}}' == 'broken' else 0)\"",
                "finalize": f"{PY} -c \"open('archived-{{name}}.txt', 'w').write('x')\""}},
            critics=[{"name": "ok", "focus": "x", "command": [PY, str(FAKES / "fake_critic.py"), "pass"]}],
            rounds={"max": 2, "stall_after": 5, "timeout_s": 120})
        self.setup_project(cfg)
        self.run_loop()
        items = self.state()["items"]
        self.assertEqual(items["openspec/add-calc"]["status"], "done")
        self.assertTrue((self.project / "archived-add-calc.txt").exists())
        self.assertEqual(items["openspec/broken"]["status"], "max_rounds")
        self.assertEqual(items["story/US-1"]["status"], "blocked")
        self.assertEqual(items["story/US-1"]["blocked_by"], ["openspec/broken"])
        self.assertFalse(any("add-calc" in p for p in self.prompts()),
                         "fully ticked change is verified without a builder round")


class TestCommands(Base):
    def test_builder_behind_a_windows_launcher_gets_its_rules_unchanged(self):
        if os.name == "nt":
            tool = self.fake / "claude.cmd"
            tool.write_text(f'@echo off\r\n"{PY}" "{FAKES / "fake_claude.py"}" %*\r\n')
        else:
            tool = self.fake / "claude"
            tool.write_text(f'#!/bin/sh\nexec "{PY}" "{FAKES / "fake_claude.py"}" "$@"\n')
            tool.chmod(0o755)
        line = 'echo "a b" && echo c'
        self.setup_project(self.config(builder={"command": [str(tool)]}, validators=[
            {"name": "tests", "run": VALIDATOR}, {"name": "odd", "run": line}]))
        self.assertEqual(self.run_loop(), 0)
        argv = json.loads((self.fake / "argv-2.json").read_text())
        self.assertNotIn("--append-system-prompt", argv)
        rules = Path(argv[argv.index("--append-system-prompt-file") + 1]).read_text(encoding="utf-8")
        self.assertIn(line, rules)
        self.assertGreater(len(rules.splitlines()), 5)

    def test_critic_can_take_its_prompt_from_a_file(self):
        code = ("import sys, pathlib; t = pathlib.Path(sys.argv[1]).read_text(encoding='utf-8'); "
                "print('{\"verdict\": \"%s\", \"findings\": []}' % ('pass' if 'acceptance critic' in t else 'fail'))")
        self.setup_project(self.config(critics=[{"name": "acceptance", "focus": "x", "prompt": "file",
                                                 "command": [PY, "-c", code, "{prompt_file}"]}]))
        self.assertEqual(self.run_loop(), 0)

    def test_check_refuses_a_prompt_file_that_no_argument_names(self):
        errors, _ = lc.check_config(lc.deep_merge(lc.DEFAULTS, self.config(
            critics=[{"name": "c", "focus": "x", "prompt": "file", "command": ["tool"]}])))
        self.assertTrue(any("{prompt_file}" in e for e in errors), errors)

    def test_unsafe_item_names_are_refused_before_anything_runs(self):
        stories = [{"id": i, "title": "t", "acceptance": ["a"]} for i in
                   ("x & calc", "a/../b", "a..b", "-rf", "x.lock", "fine-1.2_b")]
        import yaml
        self.setup_project(self.config(plans=[{"type": "stories", "file": "stories.yaml"}]))
        self.write("stories.yaml", yaml.safe_dump({"stories": stories}))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.assertEqual(autoloop.main(["--project", str(self.project), "check"]), 2)
            self.assertEqual(self.run_loop(), 2)
        for bad in ("x & calc", "a/../b", "a..b", "-rf", "x.lock"):
            self.assertIn(repr(bad), out.getvalue())
        self.assertNotIn("fine-1.2_b", out.getvalue())
        self.assertEqual(self.prompts(), [])

    def test_framework_command_runs_without_a_shell(self):
        cfg = lc.deep_merge(lc.DEFAULTS, self.config(frameworks={"openspec": {
            "validate": "openspec validate {name} && echo x"}}, plans=[{"type": "openspec"}]))
        errors, _ = lc.check_config(cfg)
        self.assertTrue(any("without a shell" in e for e in errors), errors)


class TestStop(Base):
    def test_stop_signal_ends_the_builder(self):
        self.setup_project(self.config(advisors=[]))
        env = {**os.environ, "FAKE_MODE": "sleep"}
        windows = os.name == "nt"
        loop = subprocess.Popen([PY, str(SCRIPTS / "autoloop.py"), "--project", str(self.project), "run"],
                                env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if windows else 0)
        self.addCleanup(loop.kill)
        sleeper = self.fake / "sleeper"
        deadline = time.monotonic() + 30
        while not sleeper.exists() or not sleeper.read_text():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)
        pid = int(sleeper.read_text())
        self.assertIsNotNone(procs.start_id(pid))
        loop.send_signal(signal.CTRL_BREAK_EVENT if windows else signal.SIGTERM)
        self.assertEqual(loop.wait(15), 130)
        self.assertIsNone(procs.start_id(pid))


class TestPolicy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name)
        self.pol = lc.Policy(self.p, {
            "write_paths": ["src/**"], "deny_paths": ["**/.env", ".git/**"],
            "protected_paths": ["docs/spec.md"],
            "commands": {"allow": ["npm test*", "cd app && npm test"], "deny": ["rm -rf*"]},
            "allow_tools": ["TodoWrite"], "web": False})

    def tearDown(self):
        self.tmp.cleanup()

    def d(self, tool, **inp):
        return self.pol.decide(tool, inp)[0]

    def test_rules(self):
        self.assertEqual(self.d("Write", file_path="src/a.py"), "allow")
        self.assertEqual(self.d("Write", file_path="src/../../etc/x"), "deny")
        self.assertEqual(self.d("Write", file_path="README.md"), "deny")
        self.assertEqual(self.d("Edit", file_path="src/.env"), "deny")
        self.assertEqual(self.d("Read", file_path=".env"), "deny")
        self.assertEqual(self.d("Write", file_path="docs/spec.md"), "deny")
        self.assertEqual(self.d("Read", file_path="docs/spec.md"), "allow")
        self.assertEqual(self.d("Bash", command="npm test -- --watch=false"), "allow")
        self.assertEqual(self.d("Bash", command="npm test; rm -rf ~"), "deny")
        self.assertEqual(self.d("Bash", command="npm test | tee x"), "deny")
        self.assertEqual(self.d("Bash", command="cd app && npm test"), "allow")
        self.assertEqual(self.d("Bash", command="rm -rf build"), "deny")
        self.assertEqual(self.d("Bash", command="make"), "unknown")
        self.assertEqual(self.d("WebFetch", url="https://x"), "deny")
        self.assertEqual(self.d("TodoWrite"), "allow")
        self.assertEqual(self.d("Task"), "unknown")

    def test_same_model_critic_warns(self):
        cfg = lc.deep_merge(lc.DEFAULTS, {"goal": "x", "validators": [{"name": "t", "run": "true"}],
                                          "critics": [{"name": "c", "focus": "f", "command": ["claude", "-p"]}]})
        errors, warnings = lc.check_config(cfg)
        self.assertFalse(errors)
        self.assertTrue(any("same CLI and model" in w for w in warnings))

    def test_validator_required(self):
        errors, _ = lc.check_config(lc.deep_merge(lc.DEFAULTS, {"goal": "x"}))
        self.assertTrue(any("validator" in e for e in errors))

    def test_builder_may_run_validators_verbatim(self):
        # regression from a real run: a validator with `;` was refused to the builder
        cfg = lc.deep_merge(lc.DEFAULTS, {"goal": "x", "validators": [
            {"name": "a", "run": "python3 -c \"import x; x.f()\""},
            {"name": "b", "run": "npm test", "cwd": "web"}]})
        item = pl.from_freeform(self.p, None, "autoloop-plans", goal="x")[0]
        pol = autoloop.effective_policy(self.p, cfg, item, "build")
        self.assertEqual(pol.decide("Bash", {"command": "python3 -c \"import x; x.f()\""})[0], "allow")
        self.assertEqual(pol.decide("Bash", {"command": "cd web && npm test"})[0], "allow")
        self.assertEqual(pol.decide("Bash", {"command": "python3 -c \"import x; x.g()\""})[0], "deny")
        prep = autoloop.effective_policy(self.p, cfg, item, "prepare")
        self.assertEqual(prep.decide("Write", {"file_path": "src/a.py"})[0], "deny",
                         "prepare rounds write only the plan outputs")
        self.assertEqual(prep.decide("Write", {"file_path": item.tasks_file})[0], "allow")


class TestGateMcp(unittest.TestCase):
    def test_jsonrpc_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            pol = proj / "policy.json"
            pol.write_text(json.dumps({"write_paths": ["src/**"], "commands": {"allow": []}}))
            msgs = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
                    "name": "approve", "arguments": {"tool_name": "Write", "input": {"file_path": "src/a.py"}}}},
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {
                    "name": "approve", "arguments": {"tool_name": "Bash", "input": {"command": "make"}}}},
                {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {
                    "name": "ask_person", "arguments": {"question": "Which DB?"}}},
                {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {
                    "name": "ask_person", "arguments": {"question": "Which DB?", "default": "sqlite"}}},
            ]
            cp = subprocess.run([PY, str(SCRIPTS / "gate_mcp.py"), "--project", str(proj), "--policy", str(pol),
                                 "--item", "x", "--round", "1"],
                                input="\n".join(json.dumps(m) for m in msgs) + "\n",
                                capture_output=True, text=True, timeout=30)
            out = {r["id"]: r for r in map(json.loads, cp.stdout.splitlines())}
            self.assertEqual(len(out), 6, "notification gets no reply")
            self.assertEqual(out[1]["result"]["serverInfo"]["name"], "loopgate")
            self.assertEqual({t["name"] for t in out[2]["result"]["tools"]}, {"approve", "ask_person"})
            allow = json.loads(out[3]["result"]["content"][0]["text"])
            self.assertEqual(allow, {"behavior": "allow", "updatedInput": {"file_path": "src/a.py"}})
            deny = json.loads(out[4]["result"]["content"][0]["text"])
            self.assertEqual(deny["behavior"], "deny")
            self.assertIn("Q-0001", deny["message"])
            self.assertTrue(out[5]["result"]["isError"])
            self.assertIn("Q-0002", out[6]["result"]["content"][0]["text"])
            kinds = [q["kind"] for q in lc.Inbox(proj).all()]
            self.assertEqual(kinds, ["permission", "question"])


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
        return lc.deep_merge(lc.DEFAULTS, {"plans": plans, "roadmap": roadmap or {}})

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


class TestDependencies(unittest.TestCase):
    def test_entry_point_and_tests_pin_the_same_version(self):
        def pins(path: Path) -> list[str]:
            return re.findall(r"^# dependencies = (.*)$", path.read_text(encoding="utf-8"), re.M)

        self.assertEqual(pins(SCRIPTS / "autoloop.py"), pins(Path(__file__)))
        self.assertRegex(pins(SCRIPTS / "autoloop.py")[0], r'^\["PyYAML==[\d.]+"\]$')


class TestCriticParsing(unittest.TestCase):
    def test_parse_variants(self):
        d, e = autoloop.parse_critic('text\n```json\n{"verdict":"PASS","findings":[]}\n```')
        self.assertEqual(d["verdict"], "pass")
        d, e = autoloop.parse_critic('{"verdict": "fail", "findings": [{"severity": "weird", "title": "t"}]}')
        self.assertEqual(d["findings"][0]["severity"], "high", "unknown severity is treated as high")
        d, e = autoloop.parse_critic("no json here")
        self.assertIsNone(d)
        self.assertTrue(e)


if __name__ == "__main__":
    unittest.main(verbosity=2)
