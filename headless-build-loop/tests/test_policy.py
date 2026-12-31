# /// script
# requires-python = ">=3.10"
# dependencies = ["PyYAML==6.0.5"]
# ///
"""Tests for the policy, its hook and the gate.    uv run --script tests/test_policy.py"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import loopcore as lc  # noqa: E402
import policy as po  # noqa: E402

PERMS = {"write_paths": ["src/**"], "deny_paths": ["**/.env", ".git/**"], "protected_paths": ["docs/spec.md"],
         "commands": {"allow": ["npm test*", "cd app && npm test", "git diff*", "git *", "cat *"],
                      "deny": ["rm -rf*", "git push*"]}}


class Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.p = Path(self.tmp.name).resolve() / "proj"
        (self.p / "src").mkdir(parents=True)
        self.pol = po.Policy(self.p, PERMS)


class PolicyTests(Folder):
    def d(self, tool, **inp):
        return self.pol.decide(tool, inp)[0]

    def sh(self, command):
        return self.d("Bash", command=command)

    def test_files(self):
        for tool, path, want in (
                ("Write", "src/a.py", "allow"), ("Write", "src/../../etc/x", "deny"), ("Write", "README.md", "deny"),
                ("Edit", "src/.env", "deny"), ("Read", ".env", "deny"), ("Write", "docs/spec.md", "deny"),
                ("Read", "docs/spec.md", "allow"), ("Read", "../other", "deny")):
            self.assertEqual(self.d(tool, file_path=path), want, (tool, path))
        self.assertEqual(self.d("Glob", pattern="**/*.py"), "allow")
        self.assertEqual(self.d("Glob", pattern="../**"), "deny")
        self.assertEqual(self.d("Grep", pattern="x", glob="*.py"), "allow")
        self.assertEqual(self.d("Grep", pattern="KEY", glob=".env"), "deny")
        self.assertEqual(self.d("Grep", pattern="KEY", path="config/.env"), "deny")

    @unittest.skipUnless(po.CASELESS, "names differ by case on this system")
    def test_protected_name_in_other_spelling(self):
        self.assertEqual(self.d("Read", file_path="Config/.ENV"), "deny")
        self.assertEqual(self.sh("cat Config/.ENV"), "deny")

    @unittest.skipUnless(os.name == "nt", "Windows names")
    def test_windows_names(self):
        self.assertEqual(self.d("Read", file_path=".env::$DATA"), "deny")
        drive = self.p.drive[0].lower()
        inside = f"/{drive}{self.p.as_posix()[2:]}/src"
        self.assertEqual(self.sh(f"ls {inside}"), "allow")
        self.assertEqual(self.sh(f"cat /{drive}/Users/x"), "deny")

    def test_commands(self):
        for cmd, want in (
                ("npm test -- --watch=false", "allow"), ("npm test; rm -rf ~", "deny"), ("npm test | tee x", "deny"),
                ("cd app && npm test", "allow"), ("rm -rf build", "deny"), ("rm  -rf build", "deny"), ("make", "unknown"),
                ("git push origin main", "deny"), ("git  push", "deny"), ("git -C . push", "deny"),
                ("git -c alias.x=push x", "deny"), ("git add src/a.py", "allow")):
            self.assertEqual(self.sh(cmd), want, cmd)

    def test_reading_and_searching_needs_no_setting(self):
        pol = po.Policy(self.p, {"write_paths": [], "deny_paths": ["**/.env"]})
        for cmd in ("ls", "ls -la src", "cat src/a.py", "head -n 20 src/a.py", "tail -5 src/a.py", "wc -l src/a.py",
                    "grep -rn 'def .*(x)' src", 'grep -n "a\\|b" src/a.py', "grep -A 3 /api/v1 src", "rg -n '^x$' src",
                    "find . -name '*.py' -type f", "git status", "git diff HEAD~1 -- src", "git log --oneline -5",
                    "git show HEAD:src/a.py", "git --no-pager diff --stat", "git diff --exit-code"):
            self.assertEqual(pol.decide("Bash", {"command": cmd})[0], "allow", cmd)

    def test_readers_that_write_start_something_or_leave_the_project(self):
        for cmd in ("git diff --output=../x", "git diff --outpu ../x", "git diff --ext-diff", "git log --textconv",
                    "git --git-dir=/x log", "git diff --no-index /etc/passwd src", "git show HEAD:config/.env",
                    "rg --pre prog x", "rg --pre=prog x", "find . -delete", "find . -exec rm {} +", "find . -fprintf x y",
                    "find . -execdir x", "cat ~/.ssh/id_rsa", "ls --x=~/y", "cat $HOME/x", 'cat "$HOME/x"', "cat ../x", "cat .env",
                    "cat 'config/.env'", "cat src/a.py > b", "cat src/a.py | sh", "ls *", "cat .en?", "cat .e[n]v",
                    "cat {.env,x}", "grep x /etc/passwd", "grep -f /etc/passwd src", "grep 3 /etc/passwd", "grep -A 3 x /etc/passwd", "grep -f/etc/passwd src", "grep -f.env src", "rg -nf.env src",
                    "grep -nex /etc/passwd", "grep --file=/etc/passwd x", "cat `pwd`", "cat .e\\nv", "wc --files0-from=../x",
                    "cat 'src/a.py", "cat src/a.py\nrm x", "diff <(cat .env) x", "ls $(cat .env)"):
            self.assertIn(self.sh(cmd), ("deny", "unknown"), cmd)
        self.assertEqual(self.sh("git diff --output=../x"), "deny", "although `git diff*` is allowed")
        self.assertEqual(self.sh("cat ~/.ssh/id_rsa"), "deny", "although `cat *` is allowed")

    def test_paths_count_from_the_current_folder(self):
        (self.p / "web/secrets").mkdir(parents=True)
        pol = po.Policy(self.p, {"deny_paths": ["web/secrets/**"]})
        self.assertEqual(pol.decide("Bash", {"command": "cat secrets/x"}, self.p / "web")[0], "deny")
        self.assertEqual(pol.decide("Bash", {"command": "cat ../src/a"}, self.p / "web")[0], "allow")

    def test_link_out_of_the_project(self):
        outside = self.p.parent / "outside"
        outside.mkdir()
        try:
            (self.p / "src/link").symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("no right to make links")
        self.assertEqual(self.d("Write", file_path="src/link/x"), "deny")
        self.assertEqual(self.sh("cat src/link/x"), "deny")

    def test_temporary_folder_of_the_step_can_be_read(self):
        temp = self.p.parent / "t"
        temp.mkdir()
        pol = po.Policy(self.p, {**PERMS, "read_roots": [str(temp)]})
        self.assertEqual(pol.decide("Read", {"file_path": str(temp / "log")})[0], "allow")
        self.assertEqual(pol.decide("Write", {"file_path": str(temp / "log")})[0], "deny")

    def test_other_tools(self):
        self.assertEqual([self.d(t) for t in ("ToolSearch", "TodoWrite", "mcp__loopgate__ask_person")], ["allow"] * 3)
        self.assertEqual([self.d(t) for t in ("Agent", "PowerShell", "Skill")], ["unknown"] * 3)
        self.assertEqual(self.d("WebFetch", url="https://x"), "deny")


class HookTests(Folder):
    def setUp(self):
        super().setUp()
        self.file = self.p.parent / "policy.json"
        lc.write_json_atomic(self.file, self.pol.to_json())

    def hook(self, tool, stdin=None, **inp):
        call = json.dumps({"tool_name": tool, "tool_input": inp, "cwd": str(self.p)})
        cp = subprocess.run([sys.executable, str(SCRIPTS / "policy_hook.py"), "--policy", str(self.file), "--state",
                             str(self.p), "--item", "x", "--step", "build-1"], input=stdin or call,
                            capture_output=True, text=True, timeout=30)
        if cp.returncode:
            return cp.returncode
        out = json.loads(cp.stdout)["hookSpecificOutput"]
        self.assertEqual(out["hookEventName"], "PreToolUse")
        return out["permissionDecision"], out["permissionDecisionReason"]

    def test_decides_every_call_and_files_each_kind_once(self):
        self.assertEqual(self.hook("Write", file_path="src/a.py")[0], "allow")
        self.assertEqual(self.hook("Bash", command="git push")[0], "deny")
        self.assertEqual(lc.Inbox(self.p).all(), [], "a clear refusal needs no person")
        for _ in range(2):
            decision, reason = self.hook("Bash", command="make all")
            self.assertEqual(decision, "deny")
            self.assertIn("Q-0001", reason)
        self.assertEqual([q["kind"] for q in lc.Inbox(self.p).all()], ["permission"])
        refused = [json.loads(x) for x in (self.p / ".autoloop/journal.jsonl").read_text().splitlines()]
        self.assertEqual([(r["event"], r["step"]) for r in refused], [("refused", "build-1")] * 3)

    def test_failure_ends_with_an_error_which_blocks_the_call(self):
        self.assertNotIn(self.hook("Write", stdin="not json"), (0, None))
        self.file.unlink()
        self.assertIsInstance(self.hook("Write", file_path="src/a.py"), int)
        entry = po.hook_settings(["py", "hook"])["hooks"]["PreToolUse"][0]["hooks"][0]
        self.assertEqual(entry["onFailure"], "block")


class GateTests(Folder):
    def test_jsonrpc_roundtrip(self):
        note = self.p / "note.md"

        def call(i, name, **args):
            return {"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": name, "arguments": args}}

        msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                call(3, "approve", tool_name="Bash", input={"command": "npm test"}),
                call(4, "approve", tool_name="Bash", input={"command": "npm test"}),
                call(5, "ask_person", question="Which DB?"),
                call(6, "ask_person", question="Which DB?", default="sqlite"),
                call(7, "leave_note", text="x" * 9000), call(8, "leave_note", text="try the é cache")]
        cp = subprocess.run([sys.executable, str(SCRIPTS / "gate_mcp.py"), "--state", str(self.p), "--item", "x",
                             "--step", "build-1", "--note", str(note)],
                            input="\n".join(json.dumps(m) for m in msgs) + "\n", capture_output=True, text=True, timeout=30)
        out = {r["id"]: r["result"] for r in map(json.loads, cp.stdout.splitlines())}
        self.assertEqual(len(out), 8, "a notification gets no reply")
        self.assertEqual({t["name"] for t in out[2]["tools"]}, {"approve", "ask_person", "leave_note"})
        for i in (3, 4):
            self.assertEqual(json.loads(out[i]["content"][0]["text"])["behavior"], "deny",
                             "also what the policy allows: somebody asked for a person")
        self.assertTrue(out[5]["isError"])
        self.assertIn("Q-0002", out[6]["content"][0]["text"])
        self.assertIn("4000", out[7]["content"][0]["text"])
        self.assertNotIn("isError", out[8])
        self.assertEqual(note.read_text(encoding="utf-8"), "try the é cache")
        self.assertEqual([q["kind"] for q in lc.Inbox(self.p).all()], ["permission", "question"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
