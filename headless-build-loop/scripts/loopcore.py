"""Files in .autoloop/ that several processes use: the journal, the inbox, requests and the run lock."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

STATE_DIR = ".autoloop"

# --------------------------------------------------------------------------- journal / inbox

def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())


def state_dir(project: Path) -> Path:
    d = project / STATE_DIR
    d.mkdir(parents=True, exist_ok=True)
    return d


def journal(project: Path, event: str, **fields) -> None:
    line = json.dumps({"ts": now(), "event": event, **fields}, ensure_ascii=False)
    with open(state_dir(project) / "journal.jsonl", "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def write_text_atomic(path: Path, text: str) -> None:
    """A reader sees the old file or the new one, never half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    for pause in (0.01, 0.05, 0.1, 0.3, 0.5, 1, None):
        try:
            return os.replace(tmp, path)
        except PermissionError:  # Windows, while a reader has the file open
            if pause is None:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(pause)


def write_json_atomic(path: Path, data) -> None:
    write_text_atomic(path, json.dumps(data, indent=2, ensure_ascii=False))


class Inbox:
    """Non-blocking questions and permission requests. One JSON file per item."""

    def __init__(self, project: Path):
        self.dir = state_dir(project) / "inbox"
        self.dir.mkdir(parents=True, exist_ok=True)

    def _next_path(self) -> tuple[str, Path]:
        n = 1 + max([int(p.stem[2:]) for p in self.dir.glob("Q-*.json") if p.stem[2:].isdigit()] or [0])
        while True:
            qid = f"Q-{n:04d}"
            path = self.dir / f"{qid}.json"
            try:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.close(fd)
                return qid, path
            except FileExistsError:
                n += 1

    def add(self, kind: str, item: str, step, text: str, default: str | None = None,
            options: list[str] | None = None) -> str:
        qid, path = self._next_path()
        write_json_atomic(path, {"id": qid, "kind": kind, "item": item, "round": step,
                                 "text": text, "default": default, "options": options or [],
                                 "status": "open", "answer": None, "created": now()})
        return qid

    def once(self, key: str, *args, **kw) -> str:
        """add(), but one entry per key; two hooks may ask at the same moment."""
        mark = self.dir / "keys" / hashlib.sha256(key.encode()).hexdigest()[:32]
        mark.parent.mkdir(exist_ok=True)
        try:
            fd = os.open(mark, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            qid = mark.read_text(encoding="utf-8")
            if self._status(qid) != "closed":
                return qid or "an open inbox entry"
            mark.unlink(missing_ok=True)  # the loop closed it, for example with --fresh, and here it is again
            return self.once(key, *args, **kw)
        qid = self.add(*args, **kw)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(qid)
        return qid

    def _status(self, qid: str) -> str | None:
        try:
            return json.loads((self.dir / f"{qid}.json").read_text(encoding="utf-8"))["status"]
        except (OSError, ValueError):
            return None

    def all(self) -> list[dict]:
        out = []
        for p in sorted(self.dir.glob("Q-*.json")):
            try:
                out.append(json.loads(p.read_text(encoding="utf-8")))
            except (json.JSONDecodeError, OSError):
                continue
        return out

    def close(self, qid: str | None, text: str) -> None:
        """The loop or a command dealt with the entry, so nobody has to answer it any more."""
        path = self.dir / f"{qid}.json"
        if qid and path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if data["status"] == "open":
                data.update(status="closed", answer=text, answered=now())
                write_json_atomic(path, data)

    def answer(self, qid: str, text: str) -> dict:
        path = self.dir / f"{qid}.json"
        if not path.exists():
            raise SystemExit(f"no inbox item {qid}")
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["kind"] in ("approval", "person_task"):
            raise SystemExit(f"{qid} takes a command of its own: {data['text']}")
        if data["status"] not in ("open", "answered"):
            raise SystemExit(f"{qid} is {data['status']} already; give advice with `retry <item> \"<advice>\"`")
        data.update(status="answered", answer=text, answered=now())
        write_json_atomic(path, data)
        return data

    def pending_answers(self, item: str | None = None) -> list[dict]:
        return [q for q in self.all() if q["status"] == "answered"
                and (item is None or q["item"] in (item, "*"))]

    def consume(self, qids: list[str]) -> None:
        for qid in qids:
            path = self.dir / f"{qid}.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data["status"] = "consumed"
            write_json_atomic(path, data)


# --------------------------------------------------------------------------- requests from the person

def request(project: Path, command: str, **fields) -> None:
    """Leave a request for the running loop, which reads them between steps and while it waits."""
    folder = state_dir(project) / "requests"
    write_json_atomic(folder / f"{time.time_ns():020d}-{os.getpid()}.json", {"command": command, "at": now(), **fields})


def take_requests(project: Path) -> list[tuple[Path, dict]]:
    out = []
    for p in sorted((state_dir(project) / "requests").glob("*.json")):
        try:
            out.append((p, json.loads(p.read_text(encoding="utf-8"))))
        except (json.JSONDecodeError, OSError):
            continue
    return out


# --------------------------------------------------------------------------- one run at a time

class RunLock:
    """Held by the system for as long as the process lives, so a crash cannot leave it behind."""
    FAR = 1 << 30  # Windows forbids others to read locked bytes; the message sits before them

    def __init__(self, project: Path):
        self.path = state_dir(project) / "run.lock"
        self.fh = None

    def acquire(self) -> bool:
        fh = open(self.path, "a+", encoding="utf-8")
        try:
            if os.name == "nt":
                import msvcrt
                fh.seek(self.FAR)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return False
        self.fh = fh
        fh.seek(0)
        fh.truncate()
        fh.write(json.dumps({"pid": os.getpid(), "started": now()}))
        fh.flush()
        return True

    def holder(self) -> str:
        try:
            with open(self.path, encoding="utf-8") as fh:
                data = json.loads(fh.read(500))
            return f"process {data['pid']}, started {data['started']}"
        except (OSError, ValueError, KeyError):
            return "another process"

    def release(self) -> None:
        if self.fh:
            if os.name == "nt":
                import msvcrt
                self.fh.seek(self.FAR)
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
            self.fh.close()
            self.fh = None


# --------------------------------------------------------------------------- text

def tail(text: str, n: int = 4000) -> str:
    text = text or ""
    return text if len(text) <= n else "...\n" + text[-n:]


def short(obj, n: int = 300) -> str:
    s = json.dumps(obj, ensure_ascii=False)
    return s if len(s) <= n else s[:n] + "..."


def safe_id(item_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", item_id)
