"""Starts, limits and ends every process of the loop.

- Output goes to files, so a helper that outlives its parent cannot hold a step open.
- A step that runs out of time, or a loop that stops, ends the whole process tree: a job
  object on Windows, a process group elsewhere. On macOS and Linux a process that starts
  its own session escapes that group.
- Time that the machine sleeps does not count towards a limit.
"""
from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

WINDOWS = os.name == "nt"
BEAT_S = 5
SLEEP_GAP_S = 60
KILL_WAIT_S = 5
CODE_NOT_STARTED = 126
CODE_NOT_FOUND = 127
# cmd.exe reads a launcher's arguments a second time; inside quotes these still do harm.
CMD_UNSAFE = re.compile(r'[&|<>^%!"\r\n]')


# --------------------------------------------------------------------------- commands

def split_command(cmd) -> list[str]:
    """A command from the config: a list, or a string split by the platform's own rules."""
    if not cmd:
        return []
    if not isinstance(cmd, str):
        return [str(c) for c in cmd]
    if WINDOWS:
        return _win_split(cmd)
    import shlex
    return shlex.split(cmd)


def find_program(name: str, cwd: Path | None = None) -> str | None:
    """Full path of a program, or None.

    Windows also looks in the current folder, where an agent may write. That is left out: a
    program from the project needs a path, such as `./tool`, which is relative to `cwd`.
    """
    if os.path.dirname(name):
        full = Path(name) if os.path.isabs(name) else Path(cwd or ".") / name
        return _with_extension(full) if WINDOWS else shutil.which(str(full.absolute()))
    if not WINDOWS:
        return shutil.which(name)
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        folder = folder.strip('"')
        if os.path.isabs(folder):
            hit = _with_extension(Path(folder) / name)
            if hit:
                return hit
    return None


def _with_extension(path: Path) -> str | None:
    exts = [e.lower() for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if e]
    if path.suffix.lower() in exts:
        return str(path.absolute()) if path.is_file() else None
    for ext in exts:  # npm puts a shell script without extension beside its .cmd
        p = Path(f"{path}{ext}")
        if p.is_file():
            return str(p.absolute())
    return None


def _command_line(argv: list[str], cwd: Path) -> list[str] | str:
    exe = find_program(argv[0], cwd)
    if exe is None:
        raise FileNotFoundError(argv[0])
    if not (WINDOWS and exe.lower().endswith((".cmd", ".bat"))):
        return [exe, *argv[1:]]
    for part in (exe, *argv[1:]):
        bad = CMD_UNSAFE.search(part)
        if bad:
            raise ValueError(f"{Path(exe).name} is a Windows launcher, and cmd.exe would interpret "
                             f"{bad.group()!r} in the argument {part[:80]!r}")
    # Everything is quoted; a backslash before the closing quote has to be doubled.
    quoted = " ".join('"' + re.sub(r"(\\+)$", r"\1\1", p) + '"' for p in (exe, *argv[1:]))
    comspec = os.environ.get("COMSPEC") or r"C:\Windows\System32\cmd.exe"
    return f'"{comspec}" /d /s /c "{quoted}"'


# --------------------------------------------------------------------------- time

class Stopwatch:
    """Working time against a limit. A gap between two beats of over a minute is machine sleep."""

    def __init__(self, limit: float, now=time.time, beat: float = BEAT_S):
        self.limit, self.beat, self._now = limit, beat, now
        self._last = now()
        self.worked = 0.0
        self.suspended = 0.0

    def tick(self) -> None:
        now = self._now()
        gap = max(0.0, now - self._last)  # a clock that was set back adds nothing
        self._last = now
        if gap > SLEEP_GAP_S + self.beat:
            self.suspended += gap - self.beat
            gap = self.beat
        self.worked += gap

    def left(self) -> float:
        return self.limit - self.worked


# --------------------------------------------------------------------------- running

_lock = threading.RLock()  # a signal handler may interrupt its own thread while it holds this
_running: set["_Tree"] = set()
_stopping = threading.Event()


def run(argv: list[str] | str, prompt: str | None, cwd: Path, timeout: float, log: Path,
        shell: bool = False, on_start=None, env: dict | None = None) -> dict:
    """Run one step. `argv` is a shell line when `shell` is set. Output stays in `log`.out/.err.

    `on_start(pid, start_id)` is called right after the start, so that a restarted loop can
    find a process that outlived the previous one.
    """
    out_file, err_file = Path(f"{log}.out"), Path(f"{log}.err")
    in_file = Path(f"{log}.in")
    out_file.parent.mkdir(parents=True, exist_ok=True)
    watch = Stopwatch(timeout)
    res = {"code": CODE_NOT_STARTED, "stdout": "", "stderr": "", "timeout": False, "stopped": False,
           "worked_s": 0.0, "suspended_s": 0.0}
    try:
        line = argv if shell else _command_line(argv, cwd)
    except FileNotFoundError as exc:
        return {**res, "code": CODE_NOT_FOUND, "stderr": f"not found: {exc}"}
    except ValueError as exc:
        return {**res, "stderr": str(exc)}
    in_file.write_bytes((prompt or "").encode("utf-8"))
    with open(in_file, "rb") as fin, open(out_file, "wb") as fout, open(err_file, "wb") as ferr:
        with _lock:
            if _stopping.is_set():
                return {**res, "stopped": True, "stderr": "the loop is stopping"}
            try:
                tree = _Tree(line, cwd, shell, fin, fout, ferr, env)
            except OSError as exc:
                return {**res, "stderr": f"could not start: {exc}"}
            _running.add(tree)
        try:
            if on_start:
                on_start(tree.proc.pid, start_id(tree.proc.pid))
            while True:
                try:
                    tree.proc.wait(max(0.01, min(watch.beat, watch.left())))
                    break
                except subprocess.TimeoutExpired:
                    watch.tick()
                    if watch.left() <= 0:
                        res["timeout"] = True
                        tree.kill()
                        break
        except BaseException:
            tree.kill()
            raise
        finally:
            with _lock:
                _running.discard(tree)
            tree.release()
    watch.tick()
    res.update(code=-1 if res["timeout"] else tree.proc.returncode, stopped=tree.stopped,
               stdout=out_file.read_text(encoding="utf-8", errors="replace"),
               stderr=err_file.read_text(encoding="utf-8", errors="replace"),
               worked_s=round(watch.worked, 1), suspended_s=round(watch.suspended, 1))
    if res["timeout"]:
        res["stderr"] += f"\ntimed out after {timeout:g}s (time spent waiting for a lock counts too)"
    return res


def stop_all() -> None:
    """End every running step with its tree and refuse new ones. Called when the loop stops."""
    _stopping.set()
    with _lock:
        trees = list(_running)
    for tree in trees:
        tree.stopped = True
        tree.kill()


def stop_on_signals() -> None:
    """Make a stop request end the running steps first, then raise KeyboardInterrupt."""
    def stop(signum, frame):
        stop_all()
        raise KeyboardInterrupt

    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), stop)


def allow_starts() -> None:
    _stopping.clear()


class _Tree:
    """One started process with everything it starts."""

    def __init__(self, line, cwd, shell, fin, fout, ferr, env):
        self.stopped = False
        self.job = None
        kw = {"cwd": cwd, "shell": shell, "stdin": fin, "stdout": fout, "stderr": ferr,
              "env": {**os.environ, **env} if env else None}
        if not WINDOWS:
            self.proc = subprocess.Popen(line, start_new_session=True, **kw)
            return
        self.job = _win_job()
        try:
            # Suspended, so that it cannot start anything before it is in the job.
            self.proc = subprocess.Popen(line, creationflags=CREATE_SUSPENDED, **kw)
            try:
                _win_adopt(self.job, int(self.proc._handle))
            except OSError:
                self.proc.kill()
                self.proc.wait()
                raise
        except BaseException:
            _k32.CloseHandle(self.job)
            raise

    def kill(self) -> None:
        if WINDOWS:
            with _lock:
                if self.job:
                    _k32.TerminateJobObject(self.job, 1)
        else:
            _kill_group(self.proc.pid)
        try:
            self.proc.wait(KILL_WAIT_S)
        except subprocess.TimeoutExpired:
            self.proc.kill()

    def release(self) -> None:
        """Let go of the job without ending helpers that a normal step left running."""
        if WINDOWS:
            with _lock:
                job, self.job = self.job, None
            _win_set_kill_on_close(job, False)
            _k32.CloseHandle(job)


def _kill_group(pgid: int) -> None:
    for sig, wait in ((signal.SIGTERM, 1.0), (signal.SIGKILL, 0)):
        try:
            os.killpg(pgid, sig)
        except (ProcessLookupError, PermissionError):
            return
        time.sleep(wait)


# --------------------------------------------------------------------------- after a restart

def start_id(pid: int) -> str | None:
    """Tells a process from a later one with the same pid. None when it no longer runs."""
    if WINDOWS:
        return _win_start_id(pid)
    stat = Path(f"/proc/{pid}/stat")
    if Path("/proc/self/stat").exists():
        fields = _proc_stat(stat)
        return None if fields is None else f"{_boot_id()}/{fields['start']}"
    out = subprocess.run(["ps", "-o", "stat=,lstart=", "-p", str(pid)], capture_output=True, text=True).stdout
    state, _, started = out.strip().partition(" ")
    return started.strip() if state and not state.startswith("Z") else None


def end_survivor(pid: int, started: str | None) -> bool:
    """End the tree of a step whose loop was killed. True when there was something to end.

    A process with the same pid but another start is someone else's and is left alone.
    """
    if not started:
        return False
    current = start_id(pid)
    if WINDOWS:  # the job already ended the tree with the loop; this is for what slipped through
        if current != started:
            return False
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)
        return True
    if current is not None and current != started:
        return False
    if current is None and not _group_started_after(pid, started):
        return False
    _kill_group(pid)
    return True


def _boot_id() -> str:
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def _proc_stat(path: Path) -> dict | None:
    try:
        f = path.read_text().rsplit(")", 1)[1].split()
    except (OSError, IndexError):
        return None
    return None if f[0] == "Z" else {"pgid": int(f[2]), "start": int(f[19])}


def _group_started_after(pgid: int, started: str) -> bool:
    """The leader is gone: are the members of its group still from the same step? Linux only."""
    boot, _, ticks = started.partition("/")
    if not Path("/proc/self/stat").exists() or boot != _boot_id():
        return False
    members = [s for s in map(_proc_stat, Path("/proc").glob("[0-9]*/stat")) if s and s["pgid"] == pgid]
    return bool(members) and all(m["start"] >= int(ticks) for m in members)


# --------------------------------------------------------------------------- Windows

if WINDOWS:
    import ctypes
    from ctypes import wintypes as wt

    CREATE_SUSPENDED = 0x4
    JOB_EXTENDED_LIMIT = 9  # JobObjectExtendedLimitInformation
    KILL_ON_JOB_CLOSE = 0x2000
    QUERY_LIMITED = 0x1000
    STILL_ACTIVE = 259

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _ntdll = ctypes.WinDLL("ntdll")
    _shell32 = ctypes.WinDLL("shell32", use_last_error=True)

    class _BasicLimits(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wt.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wt.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wt.DWORD), ("SchedulingClass", wt.DWORD)]

    class _ExtendedLimits(ctypes.Structure):
        _fields_ = [("Basic", _BasicLimits), ("IoInfo", ctypes.c_uint64 * 6),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    _k32.CreateJobObjectW.restype = wt.HANDLE
    _k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wt.LPCWSTR]
    _k32.SetInformationJobObject.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD]
    _k32.AssignProcessToJobObject.argtypes = [wt.HANDLE, wt.HANDLE]
    _k32.TerminateJobObject.argtypes = [wt.HANDLE, wt.UINT]
    _k32.CloseHandle.argtypes = [wt.HANDLE]
    _k32.OpenProcess.restype = wt.HANDLE
    _k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    _k32.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
    _k32.GetProcessTimes.argtypes = [wt.HANDLE] + [ctypes.POINTER(wt.FILETIME)] * 4
    _k32.LocalFree.argtypes = [ctypes.c_void_p]
    _ntdll.NtResumeProcess.argtypes = [wt.HANDLE]
    _shell32.CommandLineToArgvW.restype = ctypes.POINTER(wt.LPWSTR)
    _shell32.CommandLineToArgvW.argtypes = [wt.LPCWSTR, ctypes.POINTER(ctypes.c_int)]

    def _win_split(cmd: str) -> list[str]:
        if not cmd.strip():
            return []
        n = ctypes.c_int()
        p = _shell32.CommandLineToArgvW(cmd.strip(), ctypes.byref(n))
        if not p:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return [p[i] for i in range(n.value)]
        finally:
            _k32.LocalFree(p)

    def _win_job():
        job = _k32.CreateJobObjectW(None, None)
        if not job:
            raise ctypes.WinError(ctypes.get_last_error())
        _win_set_kill_on_close(job, True)
        return job

    def _win_set_kill_on_close(job, on: bool) -> None:
        info = _ExtendedLimits()
        info.Basic.LimitFlags = KILL_ON_JOB_CLOSE if on else 0
        if not _k32.SetInformationJobObject(job, JOB_EXTENDED_LIMIT, ctypes.byref(info), ctypes.sizeof(info)):
            raise ctypes.WinError(ctypes.get_last_error())

    def _win_adopt(job, process) -> None:
        if not _k32.AssignProcessToJobObject(job, process):
            raise ctypes.WinError(ctypes.get_last_error())
        if _ntdll.NtResumeProcess(process) != 0:
            raise OSError("could not resume the started process")

    def _win_start_id(pid: int) -> str | None:
        h = _k32.OpenProcess(QUERY_LIMITED, False, pid)
        if not h:
            return None
        try:
            code, created, x, y, z = wt.DWORD(), wt.FILETIME(), wt.FILETIME(), wt.FILETIME(), wt.FILETIME()
            if not _k32.GetExitCodeProcess(h, ctypes.byref(code)) or code.value != STILL_ACTIVE:
                return None
            if not _k32.GetProcessTimes(h, *(ctypes.byref(t) for t in (created, x, y, z))):
                return None
            return str((created.dwHighDateTime << 32) | created.dwLowDateTime)
        finally:
            _k32.CloseHandle(h)
