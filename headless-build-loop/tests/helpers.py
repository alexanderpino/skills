"""A project with a fake builder and fake critics, run inside the test's own process.

Git is real; agents, validators and other commands are functions, so that a test can crash the
loop, move the base or report a usage limit at any point.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import config as cf  # noqa: E402
import engine as en  # noqa: E402
import gitwork as gw  # noqa: E402, F401
import loopcore as lc  # noqa: E402
import plans as pl  # noqa: E402

AUTOCRLF = os.environ.get("TEST_AUTOCRLF", "false")  # true is what Git for Windows installs
TASKS = "## 1. First\n- [ ] 1.1 write a\n"
TWO = TASKS + "## 2. Second\n- [ ] 2.1 write b\n"


class Killed(BaseException):
    """The loop's process ended here; nothing after this point was saved."""


def result(code=0, out="", err="", **more) -> dict:
    return {"code": code, "stdout": out, "stderr": err, "timeout": False, "stopped": False, "worked_s": 1.0, "suspended_s": 0.0, **more}


def claude(text="done", **event) -> dict:
    ev = {"type": "result", "subtype": "success", "is_error": False, "result": text, "total_cost_usd": 0.5,
          "usage": {"input_tokens": 10, "cache_read_input_tokens": 90, "output_tokens": 5}, **event}
    return result(out=json.dumps(ev))


def limit(resets_at=None, kind="five_hour") -> dict:
    ev = {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": resets_at, "rateLimitType": kind}}
    return result(1, json.dumps(ev) + "\n" + json.dumps({"type": "result", "is_error": True, "subtype": "success", "result": "limit"}))


def verdict(*findings, earlier=(), score=10, **more) -> str:
    rows = [{"severity": s, "title": t, "where": "a.py:1", "evidence": "e", "fix": "f"} for s, t in findings]
    return json.dumps({"verdict": "fail" if findings else "pass", "score": score, "findings": rows,
                       "earlier": [{"id": i, "status": s} for i, s in earlier], **more})


class LoopCase(unittest.TestCase):
    """`self.on_<command>` hooks decide what each command does; see `start`."""

    CHANGES = {"one": TASKS}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.model = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(cls.model.cleanup)
        repo = Path(cls.model.name)
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
        with open(repo / ".git/config", "a") as fh:
            fh.write("[user]\nemail = t@example.org\nname = t\n[core]\nautocrlf = " + AUTOCRLF + "\n[commit]\ngpgsign = false\n")

    def setUp(self):
        for name in [k for k in vars(self) if k.startswith("on_")]:  # a test may start over
            delattr(self, name)
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.top = Path(self.tmp.name).resolve()
        self.p = self.top / "proj"
        shutil.copytree(self.model.name, self.p)
        self.calls: list[dict] = []
        self.said: list[str] = []
        self.time = 1_000_000.0
        self.slept = 0
        self.cfg_text: dict = {}
        self.put(".gitignore", ".autoloop/\ncache/\n")
        self.put("README.md", "readme\n")
        self.put("src/old.py", "old\n")
        for name, tasks in self.CHANGES.items():
            self.change(name, tasks)
        self.save("start")
        self.configure()

    # --- the project

    def g(self, *args, cwd=None, check=True) -> str:
        cp = subprocess.run(["git", *args], cwd=cwd or self.p, capture_output=True, text=True, encoding="utf-8")
        if check and cp.returncode:
            raise AssertionError(f"git {args}: {cp.stderr}")
        return cp.stdout.strip()

    def put(self, rel, text, at=None):
        f = (at or self.p) / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8", newline="\n")

    def save(self, message, cwd=None) -> str:
        self.g("add", "-A", cwd=cwd)
        self.g("commit", "-qm", message, cwd=cwd)
        return self.g("rev-parse", "HEAD", cwd=cwd)

    def change(self, name, tasks):
        self.put(f"openspec/changes/{name}/proposal.md", f"# Change {name}\n\nWhy: because.\n")
        if tasks:
            self.put(f"openspec/changes/{name}/tasks.md", tasks)

    def configure(self, **over):
        base = {"plans": [{"type": "openspec"}], "validators": [{"name": "tests", "run": "run-tests"}],
                "frameworks": {"openspec": {"validate": "spec-validate {name}", "finalize": "archive {name}"}},
                "critics": [{"name": "crit", "provider": "acme", "focus": "bugs", "command": ["critic"]}],
                "approval": {"plan": "auto"}, "limits": {"min_free_gb": 0, "temp_root": str(self.top / "t")}}
        self.cfg_text = cf.merge(self.cfg_text or base, over)
        self.cfg = cf.parse(json.dumps(self.cfg_text))

    # --- the fakes

    def start(self, argv, prompt, cwd, timeout, log, shell=False, on_start=None, env=None) -> dict:
        words = [argv] if shell else [str(a) for a in argv]
        name = Path(words[0]).stem if not shell else argv
        call = {"name": name, "argv": words, "prompt": prompt or "", "cwd": Path(cwd), "log": str(log), "env": env or {}, "n": 0}
        with en.threading.Lock():
            call["n"] = 1 + sum(c["name"] == name for c in self.calls)
            self.calls.append(call)
        Path(log).parent.mkdir(parents=True, exist_ok=True)
        if not Path(cwd).is_dir():  # as the real runner does
            return result(126, "", f"could not start: no folder {cwd}")
        if on_start:
            on_start(999_999_999, "gone")
        hook = getattr(self, "on_" + "".join(c if c.isalnum() else "_" for c in name), None)
        res = hook(call) if hook else None
        return result() if res is None else result(out=res) if isinstance(res, str) else res

    def on_claude(self, call):
        """The usual builder: does and ticks every task it was given, and repairs findings."""
        self.work(call)
        return claude()

    def work(self, call):
        for line in call["prompt"].splitlines():
            if line.startswith("- [ ] "):
                name = line.split()[-1]
                self.put(f"src/{name}.py", f"{name} = {call['n']}\n", call["cwd"])
                for f in [call["cwd"] / re.search(r" in (\S+tasks\.md)", call["prompt"]).group(1)]:
                    f.write_text(f.read_text(encoding="utf-8").replace(line, line.replace("[ ]", "[x]")), encoding="utf-8", newline="\n")
        if "Phase: fix" in call["prompt"]:
            self.put("src/fix.py", f"fix = {call['n']}\n", call["cwd"])

    def on_critic(self, call):
        return verdict()

    def on_archive(self, call):
        name = call["argv"][1]
        old = call["cwd"] / "openspec/changes" / name
        new = call["cwd"] / "openspec/changes/archive" / f"2026-01-01-{name}"
        if new.exists():  # as openspec does
            return result(1, "", f"Archive '{new.name}' already exists.")
        new.parent.mkdir(parents=True, exist_ok=True)
        os.replace(old, new)

    # --- the loop

    def engine(self, **kw) -> en.Engine:
        def pause(seconds):
            self.slept += 1
            if self.slept > 20000:
                raise AssertionError("the loop waits for ever")
            self.time += max(seconds, 0.001)
            self.on_pause()

        return en.Engine(self.p, self.cfg, en.load_state(self.p), start=self.start, clock=lambda: self.time, pause=pause,
                         say=lambda text, **_: self.said.append(text), **kw)

    def on_pause(self):
        pass

    def loop(self, **kw) -> int:
        """Run until it ends. A Killed that a fake raises leaves the state as a crash would."""
        e = self.engine(**kw)
        real = e.save
        e.dead = False

        def save():
            if not e.dead:
                real()

        e.save, e.report = save, (lambda *a, **k: None if e.dead else en.Engine.report(e, *a, **k))
        self.e = e
        try:
            return e.run()
        except Killed:
            raise

    def killed(self, where: str, when=lambda call: True, after=False):
        """Make the loop die at a command: before it does its work, or right after."""
        usual = getattr(self, where)

        def hook(call):
            setattr(self, where, usual)
            if not when(call):
                setattr(self, where, hook)
                return usual(call)
            if after:
                usual(call)
            self.e.dead = True
            raise Killed

        setattr(self, where, hook)
        with self.assertRaises(Killed):
            self.loop()

    def ask(self, command, item="one", **fields) -> str:
        state = en.load_state(self.p)
        said = en.apply_request(state, lc.Inbox(self.p), {"command": command, "item": item, **fields})
        en.save_state(self.p, state)
        return said

    # --- looking

    def st(self, name="one") -> dict:
        return en.load_state(self.p)["items"][f"openspec/{name}"]

    def names(self) -> list[str]:
        return [c["name"] for c in self.calls]

    def prompts(self, name="claude") -> list[str]:
        return [c["prompt"] for c in self.calls if c["name"] == name]

    def messages(self, branch="autoloop/one", base="main") -> list[str]:
        out = self.g("log", "--reverse", "--format=%s", f"{base}..{branch}")
        return out.splitlines()

    def inbox(self, kind=None) -> list[dict]:
        return [q for q in lc.Inbox(self.p).all() if q["status"] == "open" and kind in (None, q["kind"])]

    def done(self, name="one"):
        st = self.st(name)
        self.assertEqual((st["status"], st["reason"]), ("done", None), st["message"] or self.said[-5:])


def items(project: Path, cfg: dict) -> list[pl.WorkItem]:
    return pl.discover(project, cfg)
