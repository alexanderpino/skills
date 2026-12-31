# /// script
# requires-python = ">=3.10"
# dependencies = ["PyYAML==6.0.5"]
# ///
"""Tests for the command line, the config, reports and real processes.    uv run --script tests/test_cli.py"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from helpers import TASKS, TWO, LoopCase, cf, en, gw, lc, limit, result, verdict

import autoloop
import procs
import reporting

SKILL = Path(__file__).resolve().parent.parent
PY = sys.executable


class Command(LoopCase):
    def cli(self, *args, code=0) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                got = autoloop.main(["--project", str(self.p), *args])
            except SystemExit as exc:
                got = exc.code
                if isinstance(got, str):  # what Python itself does with a message
                    print(got)
                    got = 1
        self.assertEqual(got, code, out.getvalue())
        return out.getvalue()

    def yaml(self, **over):
        self.configure(**over)
        self.put("autoloop.yaml", json.dumps(self.cfg_text))


class Setup(Command):
    def test_detect_openspec_with_a_roadmap(self):
        self.g("rm", "-rq", "openspec/changes/one")
        for n in ("a-last", "b-first", "z-done"):
            self.change(n, TASKS if n != "z-done" else TASKS.replace("[ ]", "[x]"))
        self.put("roadmap/config.yaml", "items_dir: roadmap\n")
        self.put("roadmap/a-last.md", "---\nstate: ready\nneeds: [middle]\n---\n# A\n")
        self.put("roadmap/middle.md", "---\nneeds: b-first\n---\n")
        self.put("roadmap/b-first.md", "---\nneeds: []\n---\n")
        self.put("roadmap/no-front.md", "text\n")
        self.put("roadmap/z-done.md", "---\nneeds: []\n---\n")
        self.put("roadmap/shipped.md", "---\nneeds: []\n---\n")
        self.put("openspec/changes/archive/2026-01-01-shipped/tasks.md", "- [x] a\n")
        d = json.loads(self.cli("detect"))
        self.assertEqual(d["sources"], [{"type": "openspec", "items": ["b-first", "a-last", "z-done"]}], "z-done still has to be archived")
        self.assertEqual(d["suggested"]["roadmap"]["depends_on"], {"a-last": ["b-first"]})
        self.assertEqual(d["roadmap"]["without_a_change"], ["middle"])
        self.assertIn("confirm", d["ask"])
        self.assertFalse(d["config"])
        self.cli("init", "--detected", "--plan-approval", "critic", "--max-open-items", "4")
        cfg = cf.load(self.p)
        self.assertEqual((cfg["plans"], cfg["roadmap"]["order"]), ([{"type": "openspec"}], ["b-first", "a-last", "z-done"]))
        self.assertEqual((cfg["approval"]["plan"], cfg["limits"]["max_open_items"]), ("critic", 4))

    def test_detect_nothing_and_several(self):
        self.g("rm", "-rq", "openspec")
        d = json.loads(self.cli("detect"))
        self.assertEqual((d["sources"], d["suggested"]), ([], {}))
        self.assertIn("what to build", d["ask"])
        self.assertIn("nothing was found", self.cli("init", "--detected", code=2))
        self.assertFalse((self.p / "autoloop.yaml").exists())
        self.put("specs/001-login/spec.md", "# Login\n")
        self.put("ROADMAP.md", "## One\n- [ ] a\n## Two\n- [x] b\n")
        d = json.loads(self.cli("detect"))
        self.assertEqual([s["type"] for s in d["sources"]], ["speckit", "checklist"])
        self.assertIn("which of these", d["ask"])

    def test_template_is_a_valid_config_without_unknown_settings(self):
        text = (SKILL / "templates/autoloop.yaml").read_text(encoding="utf-8")
        cfg = cf.parse(text)
        errors, warnings = cf.check(cfg)
        self.assertEqual(errors, [])
        self.assertFalse([w for w in warnings if "unknown" in w], warnings)
        raw = cf.yaml.safe_load(text)
        for part, given in raw.items():
            if isinstance(given, dict) and part not in ("roadmap", "frameworks"):
                for key, value in given.items():
                    if (part, key) not in {("permissions", "write_paths"), ("permissions", "commands")}:
                        self.assertEqual(value, cf.DEFAULTS[part][key], f"{part}.{key} says it shows the default")

    def test_init_leaves_an_existing_config(self):
        self.put("autoloop.yaml", "goal: mine\n")
        self.assertIn("exists", self.cli("init"))
        self.assertEqual((self.p / "autoloop.yaml").read_text(), "goal: mine\n")

    def test_check_shows_the_order_and_warns_without_one(self):
        self.change("b", TASKS)
        self.yaml()
        out = self.cli("check")
        self.assertIn("neither an order nor dependencies", out)
        self.assertRegex(out, r"1\. openspec/b\s+2\. openspec/one")
        self.yaml(roadmap={"depends_on": {"b": ["one"]}})
        out = self.cli("check")
        self.assertNotIn("neither", out)
        self.assertIn("2. openspec/b  <- openspec/one", out)
        self.assertEqual(self.cli("run", "--dry-run").count("openspec/b"), 1)
        self.assertFalse((self.p / ".autoloop/state.json").exists())

    def test_check_names_what_is_gone_or_wrong(self):
        cases = [({"builder": {"resume": True}}, "leave_note"), ({"git": {"commit_per_item": True}}, "workspace"),
                 ({"critics": [{"name": "c", "provider": "x", "focus": "f", "command": ["c"], "on_error": "ignore"}]}, "max_errors"),
                 ({"critics": [{"name": "c", "focus": "f", "command": ["c"]}]}, "provider"), ({"validators": []}, "validator"),
                 ({"frameworks": {"openspec": {"validate": "a {name} && b"}}}, "without a shell"),
                 ({"review": {"levels": {"heavy": {"critics": 2}}}}, "fewer"), ({"approval": {"plan": "maybe"}}, "ask, critic or auto"),
                 ({"critics": [{"name": "c", "provider": "x", "focus": "f", "prompt": "file", "command": ["c"]}]}, "{prompt_file}")]
        for over, text in cases:
            with self.subTest(text):
                self.cfg_text = {}
                self.yaml(**over)
                self.assertRegex(self.cli("check", code=2), f"error: .*{re.escape(text)}")
                self.assertIn("error:", self.cli("run", code=2))
        self.cfg_text = {}
        self.yaml(rounds={"mx": 3}, builder={"command": ["critic"]})
        out = self.cli("check")
        self.assertIn("unknown setting `rounds.mx`", out)
        self.assertIn("same CLI and model", out)

    def test_check_refuses_unsafe_integration(self):
        self.put("src/ship.py", "")
        self.g("update-ref", "refs/remotes/origin/main", "HEAD")
        good = {"workspace": {"base": "origin/main"}, "integrate": {"refresh": "git fetch", "commands": ["git version {branch}"]}}
        self.yaml(**good)
        self.cli("check")
        for over, text in (({"critics": []}, "critic"), ({"integrate": {"refresh": None}}, "integrate.refresh"), ({"workspace": {"base": None}}, "workspace.base"),
                           ({"workspace": {"base": "main"}}, "checked out"), ({"integrate": {"commands": ["python src/ship.py"]}}, "src/ship.py")):
            with self.subTest(text):
                self.cfg_text = {}
                self.yaml(**good)
                self.yaml(**over)
                self.assertIn(text, self.cli("check", code=2))

    def test_unsafe_names_two_items_with_one_branch_and_no_git(self):
        self.put("stories.yaml", json.dumps({"stories": [{"id": i, "title": "t", "acceptance": ["a"]} for i in ("x & calc", "a/../b", "-rf", "fine-1")]}))
        self.yaml(plans=[{"type": "stories", "file": "stories.yaml"}])
        out = self.cli("check", code=2)
        for bad in ("x & calc", "a/../b", "-rf"):
            self.assertIn(repr(bad), out)
        self.assertNotIn("fine-1", out)
        self.put("specs/one/spec.md", "# One\n")
        self.cfg_text = {}
        self.yaml(plans=[{"type": "openspec"}, {"type": "speckit"}])
        self.assertIn("{kind}", self.cli("check", code=2))
        self.yaml(workspace={"branch": "x/{kind}-{name}"})
        self.cli("check")
        os.replace(self.p / ".git", self.top / "gone")
        self.assertIn("git", self.cli("run", code=2))

    def test_unknown_command_in_a_plan(self):
        self.change("one", "## 1. A\n- [ ] 1.1 [loop:bench] x\n")
        self.yaml()
        self.assertIn("bench", self.cli("check", code=2))


class Deciding(Command):
    def test_commands_for_the_person(self):
        self.yaml(approval={"plan": "ask"})
        self.assertEqual(self.loop(), 3)
        self.assertIn("approval openspec/one", self.cli("inbox"))
        self.assertIn("no item is named", self.cli("approve", "two", code=1))
        self.assertIn("plan approved", self.cli("approve", "one"))
        self.assertIn("does not wait", self.cli("approve", "one", code=1))
        self.assertNotIn("approval", self.cli("inbox"))
        self.cli("level", "one", "light", "tiny")
        self.assertIn("no open task", self.cli("close", "one", "1.1", code=1))
        self.assertEqual(self.loop(), 0)
        out = self.cli("why", "one")
        for text in ("approve", "by: person", "tiny", "light", "crit", self.e.config_hash):
            self.assertIn(text, out)
        self.assertIn("counts as integrated", self.cli("integrated", "one"))
        self.assertIn("(merged)", (self.p / ".autoloop/REPORT.md").read_text() if self.loop() == 0 else "")

    def test_why_for_the_other_modes(self):
        for mode, texts in (("auto", ["plan_approved", "by: auto"]), ("critic", ["by: critic", '"crit": 10', "pass_score: 9"])):
            with self.subTest(mode):
                self.setUp()
                self.yaml(approval={"plan": mode})
                self.loop()
                out = self.cli("why", "one")
                for t in [*texts, "code_reviewed", "normal"]:
                    self.assertIn(t, out)

    def test_request_while_the_loop_runs(self):
        self.yaml(approval={"plan": "ask"})
        self.loop()
        lock = lc.RunLock(self.p)
        self.assertTrue(lock.acquire())
        self.addCleanup(lock.release)
        self.assertIn("handed to the running loop", self.cli("approve", "one"))
        self.assertEqual(self.st()["status"], "parked")
        self.assertIn("already runs", self.cli("run", code=2))
        lock.release()
        self.assertEqual(self.loop(), 0)

    def test_old_state_is_refused_and_fresh_starts_over(self):
        self.yaml()
        self.put(".autoloop/state.json", '{"items": {"openspec/one": {"status": "stalled"}}}')
        self.assertIn("--fresh", str(self._refused()))
        self.assertIn("--fresh", self.cli("check", code=2))
        self.assertIn("--fresh", self.cli("run", code=2))
        self.assertEqual(autoloop._fresh(self.p, None), en.new_state())

    def test_request_reads_the_state_only_when_it_has_the_lock(self):
        self.yaml(approval={"plan": "ask"})
        self.loop()
        usual = lc.RunLock.acquire

        def acquire(lock):  # the loop saves its last step just before it lets go
            state = en.load_state(self.p)
            state["items"]["openspec/one"]["notes"].append("LAST-STEP")
            en.save_state(self.p, state)
            return usual(lock)

        with mock.patch.object(lc.RunLock, "acquire", acquire):
            self.cli("approve", "one")
        self.assertIn("LAST-STEP", self.st()["notes"])

    def test_retry_of_all_leaves_what_waits_for_the_person(self):
        self.yaml(approval={"plan": "ask"})
        self.loop()
        self.cli("run", "--retry", code=3)
        self.assertEqual(len(self.inbox("approval")), 1)

    def test_answer_names_the_right_command(self):
        self.yaml(approval={"plan": "ask"})
        self.loop()
        q = self.inbox("approval")[0]["id"]
        self.assertIn("approve openspec/one", self.cli("answer", q, "yes", code=1))
        self.assertEqual(len(self.inbox("approval")), 1)
        self.assertIn("no inbox item", self.cli("answer", "Q-9999", "yes", code=1))

    def test_answer_for_an_item_that_is_done(self):
        self.yaml()
        note = lc.Inbox(self.p).add("permission", "openspec/one", "build", "may I?")
        self.assertIn("only in autoloop.yaml", self.cli("answer", note, "yes"))
        qid = lc.Inbox(self.p).add("question", "openspec/one", "build", "Which?", "v1")
        self.assertIn("next round", self.cli("answer", qid, "v2"))
        self.loop()
        qid = lc.Inbox(self.p).add("question", "openspec/one", "build", "Which?", "v1")
        self.assertIn("finished already", self.cli("answer", qid, "v2"))

    def test_script_of_integrate_that_a_builder_may_write(self):
        self.put("src/ship.py", "x\n")
        self.put("tools/x.py", "x\n")
        for word in ("src/ship.py", "tools/../src/ship.py", str(self.p / "src/ship.py")):
            self.configure(workspace={"base": "origin/main"}, integrate={"refresh": "git fetch", "commands": [["python", word]]})
            self.assertIn("src/ship.py, which a builder may write", " ".join(cf._writable_scripts(self.p, self.cfg)), word)

    def test_old_logs_go_and_decisions_stay(self):
        self.loop()
        now, day = time.time(), 86400
        journal = lc.state_dir(self.p) / "journal.jsonl"
        for days, event in ((40, "step"), (40, "decision"), (1, "step")):
            at = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now - days * day))
            with open(journal, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"ts": at, "event": event, "mark": f"{event}-{days}"}) + "\n")
        e = self.engine()
        logs = e.ws.logs("openspec/one")
        e.state["items"]["openspec/one"]["touched"] = now  # the clock of these tests stands in 1970
        e.ws.old_logs(e.state, now)
        text = journal.read_text(encoding="utf-8")
        self.assertEqual([m in text for m in ("step-40", "decision-40", "step-1")], [False, True, True])
        self.assertTrue(logs.exists())
        e.state["items"]["openspec/one"]["touched"] = now - 40 * day
        e.ws.old_logs(e.state, now)
        self.assertFalse(logs.exists())

    def test_needs_of_a_roadmap_item_as_text(self):
        import detect
        self.put("roadmap/config.yaml", "x: 1\n")
        self.put("roadmap/m.md", "---\nneeds: a, b\n---\n")
        self.assertEqual(detect._roadmap_needs(self.p)[0]["m"], ["a", "b"])

    def test_fresh_for_an_item_that_never_started(self):
        self.yaml()
        self.assertEqual(self.cli("run", "--fresh", "--item", "nope", code=1).count("Traceback"), 0)
        self.assertEqual(autoloop._fresh(self.p, ["one"])["items"], {})

    def test_claude_as_a_critic_has_to_show_its_limits(self):
        for form, warned in (("json", True), ("stream-json", False)):
            self.yaml(critics=[{"name": "c", "provider": "anthropic", "focus": "f", "command": ["claude", "-p", "--model", "x", "--output-format", form]}])
            self.assertEqual("stream-json" in " ".join(cf.check(self.cfg)[1]), warned)

    def test_versions_that_are_too_old(self):
        self.yaml(builder={"command": ["claude"]})
        for out, code, text in (("2.1.200 (Claude Code)", 0, "too old"), ("", 1, "no version"), ("2.1.358 (Claude Code)", 0, "")):
            real = subprocess.run

            def fake(argv, *a, **k):
                return subprocess.CompletedProcess(argv, code, out, "") if argv[-1] == "--version" and argv[0] == "claude" else real(argv, *a, **k)

            with mock.patch.object(procs, "find_program", lambda n: n), mock.patch.object(cf.subprocess, "run", fake):
                errors = cf._claude_version(self.cfg)
            self.assertIn(text, " ".join(errors))
            self.assertEqual(bool(errors), bool(text))
        with mock.patch.object(gw, "version", lambda: (2, 30)):
            self.assertIn("git", self.cli("check", code=2))

    def _refused(self):
        with self.assertRaises(SystemExit) as c:
            en.load_state(self.p)
        return c.exception

    def test_clean_lists_and_removes_only_what_is_saved(self):
        self.change("two", TASKS)
        self.save("two")
        self.yaml(workspace={"remove": "never"})
        self.loop()
        a, b = (Path(self.st(n)["worktree"]) for n in ("one", "two"))
        self.put("src/new.py", "unsaved\n", b)
        self.assertIn(str(a), self.cli("clean", "--list"))
        self.assertTrue(a.exists())
        out = self.cli("clean")
        self.assertIn("kept", out)
        self.assertEqual((a.exists(), b.exists()), (False, True))


class Telling(Command):
    def status(self) -> dict:
        return json.loads((self.p / ".autoloop/status.json").read_text(encoding="utf-8"))

    def test_metrics(self):
        self.on_critic = lambda call: result(0, verdict(), suspended_s=7200.0)
        self.yaml()
        self.assertEqual(self.loop(), 0)
        rows = reporting.rows(self.p, "metrics.jsonl")
        build = next(r for r in rows if r["kind"] == "build")
        critic = next(r for r in rows if r["agent"] and r["kind"] != "build")
        self.assertEqual((build["tokens_in"], build["tokens_out"], build["cost_usd"], build["provider"]), (100, 5, 0.5, "anthropic"))
        self.assertIsNone(critic["tokens_in"])
        self.assertEqual(critic["suspended_s"], 7200)
        self.assertGreater(build["free_gb_before"], 0)
        out = self.cli("metrics")
        self.assertIn("tokens of 1 calls are unknown", out)
        self.assertRegex(out, r"openspec/one +1 ")
        self.assertRegex(out, r"120m")

    def test_status_while_waiting_and_what_is_next(self):
        for n in range(2, 10):
            self.change(f"n{n}", TASKS)
        self.save("ten")
        self.configure(roadmap={"depends_on": {"one": ["n9"]}})
        until, seen = self.time + 600, []
        usual = self.on_claude
        self.on_claude = lambda call: limit(until) if self.time < until else usual(call)
        self.on_pause = lambda: seen.append(self.status())
        self.loop()
        s = seen[0]
        self.assertEqual((s["state"], s["schema"]), ("waiting", 1))
        self.assertEqual(s["waiting"][0]["until"][:16], reporting.iso(until + 0)[:16])
        self.assertIn("anthropic", s["waiting"][0]["for"])
        self.assertEqual([i["item"] for i in s["next"]], [f"openspec/n{n}" for n in range(2, 10)] + ["openspec/one"])
        self.assertEqual(s["next"][-1]["blocked"], "waits for openspec/n9")
        self.assertEqual(self.status()["state"], "stopped")

    def test_reader_never_sees_half_a_file(self):
        self.change("one", TWO)
        self.save("two")
        bad, end = [], threading.Event()
        path = self.p / ".autoloop/status.json"

        def read():
            while not end.is_set():
                try:
                    json.loads(path.read_text(encoding="utf-8"))
                except FileNotFoundError:
                    pass
                except PermissionError:
                    pass  # Windows, at the moment of replacing: the reader tries again
                except ValueError as exc:
                    bad.append(exc)

        t = threading.Thread(target=read)
        t.start()
        try:
            self.assertEqual(self.loop(), 0)
        finally:
            end.set()
            t.join()
        self.assertEqual(bad, [])

    def test_a_view_that_cannot_be_written_stops_nothing(self):
        """Another program can keep a file open for longer than any wait, on Windows."""
        real, views, held = os.replace, ("status.json", "dashboard.html"), [True]

        def replace(src, dst):
            if held[0] and Path(dst).name in views:
                raise PermissionError(13, "in use", str(dst))
            return real(src, dst)

        with mock.patch.object(lc.os, "replace", replace), mock.patch.object(lc.time, "sleep"):
            self.assertEqual(self.loop(), 0, self.e.message)
            self.done()
            held[0] = False
            self.e.report(False)
        self.assertEqual(self.status()["state"], "stopped")
        self.assertEqual(list((self.p / ".autoloop").glob("*.tmp")), [])

    def test_dashboard_shows_markup_as_text(self):
        self.put("openspec/changes/one/proposal.md", "# </script><script>alert(1)</script>\n")
        self.save("nasty")
        self.loop()
        page = (self.p / ".autoloop/dashboard.html").read_text(encoding="utf-8")
        self.assertNotIn("<script>alert", page)
        data = re.search(r'type="application/json">(.*?)</script>', page, re.S).group(1)
        self.assertIn("</script><script>alert(1)</script>", json.loads(data)["done"][0]["title"])
        self.assertNotRegex(page, r"innerHTML|https?://")

    def test_docker_disk_file(self):
        disk = self.top / "Docker/wsl/disk/docker_data.vhdx"
        disk.parent.mkdir(parents=True)
        with open(disk, "wb") as fh:
            fh.truncate(3 * 1024 ** 3)
        self.configure(limits={"docker_disk_warn_gb": 2})
        with mock.patch.dict(os.environ, LOCALAPPDATA=str(self.top)):
            self.engine().run()
        self.assertIn(str(disk), " ".join(self.status()["notes"]))


FAKE = r'''
import json, os, pathlib, subprocess, sys, time
prompt, argv = sys.stdin.read(), sys.argv[1:]
if os.environ.get("FAKE_SLEEP"):
    pathlib.Path(os.environ["FAKE_SLEEP"]).write_text(str(os.getpid())); time.sleep(60)
hook = json.load(open(argv[argv.index("--settings") + 1]))["hooks"]["PreToolUse"][0]["hooks"][0]
def ask(tool, **inp):
    args = [hook["command"], *hook.get("args", [])]
    out = subprocess.run(args if "args" in hook else hook["command"], shell="args" not in hook, capture_output=True, text=True,
                         input=json.dumps({"tool_name": tool, "tool_input": inp, "cwd": os.getcwd()}))
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)["hookSpecificOutput"]["permissionDecision"]
assert ask("Write", file_path="src/a.py", content="x") == "allow"
assert ask("Write", file_path="README.md", content="x") == "deny"
assert ask("Bash", command="git push origin main") == "deny"
rules = pathlib.Path(argv[argv.index("--append-system-prompt-file") + 1]).read_text(encoding="utf-8")
assert 'echo "a b" && echo c' in rules
pathlib.Path("src").mkdir(exist_ok=True); pathlib.Path("src/a.py").write_text("a = 1\n")
f = pathlib.Path("openspec/changes/one/tasks.md"); f.write_text(f.read_text().replace("[ ]", "[x]"), newline="\n")
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "ok"}))
'''


class RealProcesses(Command):
    """The whole program with real processes, a builder behind a launcher and the real hook."""

    def setUp(self):
        super().setUp()
        self.put("fake.py", FAKE, self.top)
        fake = self.top / "fake.py"
        if os.name == "nt":
            tool = self.top / "agent.cmd"
            tool.write_text(f'@echo off\r\n"{PY}" "{fake}" %*\r\n')
        else:
            tool = self.top / "agent"
            tool.write_text(f'#!/bin/sh\nexec "{PY}" "{fake}" "$@"\n')
            tool.chmod(0o755)
        critic = "import sys, pathlib; t = pathlib.Path(sys.argv[1]).read_text(encoding='utf-8'); assert '+a = 1' in t; print('{\"verdict\": \"pass\", \"findings\": []}')"
        self.yaml(builder={"command": [str(tool)]}, validators=[{"name": "odd", "run": 'echo "a b" && echo c'}],
                  critics=[{"name": "c", "provider": "p", "focus": "x", "prompt": "file", "command": [PY, "-c", critic, "{prompt_file}"]}],
                  frameworks={"openspec": {"validate": None, "finalize": None}})

    def program(self, *args, **env):
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        return subprocess.Popen([PY, str(SKILL / "scripts/autoloop.py"), "--project", str(self.p), *args], env={**os.environ, **env},
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, creationflags=flags)

    def test_whole_program(self):
        p = self.program("run")
        out = p.communicate(timeout=60)[0]
        self.assertEqual(p.returncode, 0, out)
        self.done()
        self.assertEqual(self.g("show", "autoloop/one:src/a.py"), "a = 1")
        self.assertIn('"refused"', (self.p / ".autoloop/journal.jsonl").read_text(encoding="utf-8"))

    def test_stop_signal_ends_the_builder_and_a_restart_goes_on(self):
        pid_file = self.top / "pid"
        p = self.program("run", FAKE_SLEEP=str(pid_file))
        self.addCleanup(p.kill)
        end = time.monotonic() + 30
        while not pid_file.exists() or not pid_file.read_text():
            self.assertLess(time.monotonic(), end)
            time.sleep(0.05)
        pid = int(pid_file.read_text())
        p.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGTERM)
        out = p.communicate(timeout=20)[0]
        self.assertEqual(p.returncode, 130, out)
        self.assertIsNone(procs.start_id(pid))
        self.assertEqual(self.status_of(), "active")
        p = self.program("run")
        self.assertEqual((p.communicate(timeout=60)[0] and p.returncode), 0)

    def test_builder_that_outlives_a_killed_loop(self):
        pid_file = self.top / "pid"
        p = self.program("run", FAKE_SLEEP=str(pid_file))
        while not pid_file.exists() or not pid_file.read_text():
            time.sleep(0.05)
        pid = int(pid_file.read_text())
        p.kill()
        p.communicate()
        p = self.program("run")
        out = p.communicate(timeout=60)[0]
        self.assertEqual(p.returncode, 0, out)
        self.assertIsNone(procs.start_id(pid))

    def status_of(self) -> str:
        return self.st()["status"]


class Pins(unittest.TestCase):
    def test_entry_point_and_tests_pin_the_same_version(self):
        files = [SKILL / "scripts/autoloop.py", *(SKILL / "tests").glob("test_*.py")]
        pins = {m for f in files for m in re.findall(r"^# dependencies = (.*)$", f.read_text(encoding="utf-8"), re.M)}
        self.assertEqual(len(pins), 1)
        self.assertRegex(pins.pop(), r'^\["PyYAML==[\d.]+"\]$')


if __name__ == "__main__":
    unittest.main(verbosity=2)
