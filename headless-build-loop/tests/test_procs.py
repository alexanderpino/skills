# /// script
# requires-python = ">=3.10"
# dependencies = ["PyYAML==6.0.5"]
# ///
"""Tests for starting, limiting and ending processes. Offline.

    uv run --script tests/test_procs.py
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import procs  # noqa: E402

PY = sys.executable
WINDOWS = os.name == "nt"
ECHO = "import sys, json; print(json.dumps([sys.argv[1:], sys.stdin.read()]))"
# Starts a sleeping grandchild that keeps this process's output open, and notes its pid.
SPAWN = ("import subprocess, sys, pathlib, time; "
         "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
         "pathlib.Path('grandchild').write_text(str(p.pid)); time.sleep(float(sys.argv[1]))")


def alive(pid: int) -> bool:
    if WINDOWS:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
        return str(pid) in out
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except FileNotFoundError:
        return False


def gone(pid: int, within: float = 10) -> bool:
    """The requirement: the whole tree has ended within 10 seconds."""
    deadline = time.monotonic() + within
    while alive(pid):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.1)
    return True


def kill(pid: int) -> None:
    if alive(pid):
        cmd = ["taskkill", "/F", "/PID", str(pid)] if WINDOWS else ["kill", "-9", str(pid)]
        subprocess.run(cmd, capture_output=True)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.dir = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def run_(self, argv, prompt=None, timeout=30, **kw):
        return procs.run(argv, prompt, self.dir, timeout, self.dir / "step", **kw)

    def grandchild(self) -> int:
        pid = int((self.dir / "grandchild").read_text())
        self.addCleanup(kill, pid)
        return pid

    def on_path(self) -> str:
        """A folder on PATH with a launcher `tool`, as npm installs it."""
        d = self.dir / "bin dir (x86)"
        d.mkdir()
        (d / "echo.py").write_text(ECHO)
        if WINDOWS:
            (d / "tool").write_text("#!/bin/sh\nexit 9\n")  # npm puts a shell script beside it
            (d / "tool.cmd").write_text(f'@echo off\r\n"{PY}" "%~dp0echo.py" %*\r\n')
        else:
            (d / "tool").write_text(f'#!/bin/sh\nexec "{PY}" "$(dirname "$0")/echo.py" "$@"\n')
            (d / "tool").chmod(0o755)
        p = mock.patch.dict(os.environ, {"PATH": f"{d}{os.pathsep}{os.environ['PATH']}"})
        p.start()
        self.addCleanup(p.stop)
        return "tool"


class CommandTests(Base):
    @unittest.skipUnless(WINDOWS, "Windows path rules")
    def test_backslashes_survive(self):
        self.assertEqual(procs.split_command(r'C:\Tools\py.exe -c "a b" "C:\x y\z.txt"'),
                         [r"C:\Tools\py.exe", "-c", "a b", r"C:\x y\z.txt"])

    @unittest.skipIf(WINDOWS, "POSIX quoting rules")
    def test_posix_quoting(self):
        self.assertEqual(procs.split_command("a 'b c' d\\ e"), ["a", "b c", "d e"])

    def test_empty_and_list_commands(self):
        self.assertEqual(procs.split_command(""), [])
        self.assertEqual(procs.split_command(None), [])
        self.assertEqual(procs.split_command(["a b", 1]), ["a b", "1"])

    def test_launcher_gets_arguments_and_prompt_unchanged(self):
        args = ["-p", "", "two words", "Read(./.git/**)", "trailing\\", "a=b;c,d"]
        r = self.run_([self.on_path(), *args], "héllo\n")
        self.assertEqual(r["code"], 0, r["stderr"])
        self.assertEqual(__import__("json").loads(r["stdout"]), [args, "héllo\n"])

    @unittest.skipUnless(WINDOWS, "only cmd.exe reads arguments again")
    def test_launcher_refuses_what_cmd_would_interpret(self):
        tool = self.on_path()
        for bad in ("x & echo hacked", "%PATH%", 'a"b', "a\nb", "a|b", "a>b", "a^b", "a!b"):
            r = self.run_([tool, bad])
            self.assertEqual(r["code"], 126, bad)
            self.assertIn("cmd.exe", r["stderr"])

    def test_same_characters_are_fine_without_a_launcher(self):
        r = self.run_([PY, "-c", ECHO, 'x & "y" %PATH%'], "")
        self.assertEqual(__import__("json").loads(r["stdout"])[0], ['x & "y" %PATH%'])

    def test_unknown_program(self):
        self.assertEqual(self.run_(["no-such-program-xyz"])["code"], 127)

    @unittest.skipUnless(WINDOWS, "Windows searches the current folder")
    def test_program_planted_in_the_project_is_not_started(self):
        (self.dir / "planted-tool.cmd").write_text("@echo planted\r\n")
        old = os.getcwd()
        os.chdir(self.dir)
        try:
            self.assertEqual(self.run_(["planted-tool"])["code"], 127)
        finally:
            os.chdir(old)

    def test_shell_line(self):
        r = self.run_("echo one&& echo two", shell=True)
        self.assertEqual(r["stdout"].split(), ["one", "two"])


class LifetimeTests(Base):
    def test_helper_does_not_hold_a_finished_step(self):
        t = time.monotonic()
        r = self.run_([PY, "-c", SPAWN, "0"])
        self.assertLess(time.monotonic() - t, 10)
        self.assertEqual((r["code"], r["timeout"]), (0, False))
        self.assertTrue(alive(self.grandchild()), "a helper of a normal step is left alone")

    def test_timeout_ends_the_whole_tree(self):
        t = time.monotonic()
        r = self.run_([PY, "-c", SPAWN, "60"], timeout=6)  # time for two slow Python starts
        self.assertLess(time.monotonic() - t, 6 + 8)
        self.assertTrue(r["timeout"])
        self.assertIn("timed out after 6s", r["stderr"])
        self.assertIn("lock", r["stderr"])
        time.sleep(0.5)
        self.assertFalse(alive(self.grandchild()))

    def test_stop_ends_running_steps_and_refuses_new_ones(self):
        out = []
        th = threading.Thread(target=lambda: out.append(self.run_([PY, "-c", SPAWN, "60"], timeout=50)))
        th.start()
        deadline = time.monotonic() + 15
        while not (self.dir / "grandchild").exists() or not (self.dir / "grandchild").read_text():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)
        procs.stop_all()
        self.addCleanup(procs.allow_starts)
        th.join(10)
        self.assertFalse(th.is_alive())
        time.sleep(0.5)
        self.assertFalse(alive(self.grandchild()))
        self.assertTrue(out[0]["stopped"])
        self.assertTrue(self.run_([PY, "-c", "pass"])["stopped"])

    def test_output_so_far_survives_a_timeout(self):
        r = self.run_([PY, "-uc", "import time; print('partial'); time.sleep(60)"], timeout=6)
        self.assertIn("partial", r["stdout"])

    def test_killed_loop(self):
        """A loop killed hard: Windows ends the tree itself, elsewhere the restart does."""
        code = (f"import sys; sys.path.insert(0, {str(Path(procs.__file__).parent)!r}); import procs, pathlib; "
                f"d = pathlib.Path({str(self.dir)!r}); "
                "procs.run([sys.executable, '-c', " + repr(SPAWN) + ", '60'], None, d, 50, d / 'step', "
                "on_start=lambda pid, sid: (d / 'child').write_text(f'{pid} {sid}'))")
        loop = subprocess.Popen([PY, "-c", code])
        deadline = time.monotonic() + 15
        while not (self.dir / "grandchild").exists() or not (self.dir / "grandchild").read_text():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)
        loop.kill()
        loop.wait()
        if not WINDOWS:
            time.sleep(1)  # nobody ends them until the restart
        gc = self.grandchild()
        pid, sid = (self.dir / "child").read_text().split(" ", 1)
        if not WINDOWS:
            self.assertFalse(procs.end_survivor(int(pid), "another start"), "a reused pid is left alone")
            self.assertTrue(alive(gc))
            self.assertTrue(procs.end_survivor(int(pid), sid))
        self.assertTrue(gone(int(pid)))
        self.assertTrue(gone(gc))

    def test_start_id_tells_processes_apart(self):
        self.assertIsNotNone(procs.start_id(os.getpid()))
        self.assertEqual(procs.start_id(os.getpid()), procs.start_id(os.getpid()))
        p = subprocess.Popen([PY, "-c", "pass"])
        p.wait()
        self.assertIsNone(procs.start_id(p.pid), "a finished process has no start")


class StopwatchTests(unittest.TestCase):
    def test_machine_sleep_is_not_working_time(self):
        t = [1000.0]
        w = procs.Stopwatch(3600, now=lambda: t[0], beat=5)
        for _ in range(240):  # 20 minutes of beats
            t[0] += 5
            w.tick()
        t[0] += 4 * 3600
        w.tick()
        self.assertAlmostEqual(w.left(), 40 * 60, delta=10)
        self.assertAlmostEqual(w.suspended, 4 * 3600, delta=10)

    def test_slow_beat_is_work_and_a_clock_set_back_is_ignored(self):
        t = [1000.0]
        w = procs.Stopwatch(100, now=lambda: t[0], beat=5)
        t[0] += 50
        w.tick()
        self.assertAlmostEqual(w.left(), 50)
        t[0] -= 3600
        w.tick()
        self.assertAlmostEqual(w.left(), 50)
        self.assertEqual(w.suspended, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
