"""Folders of the loop outside the project: worktrees and temporary files. It removes only what is its own."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

import gitwork as gw
import loopcore as lc

GB = 1024 ** 3


def safe_id(item_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", item_id)


class Workspace:
    def __init__(self, project: Path, cfg: dict):
        self.project, self.cfg = project, cfg
        root = cfg["workspace"]["root"] or f"../.autoloop-worktrees/{project.name}"
        self.root = Path(os.path.normpath(project / Path(root).expanduser()))
        own = hashlib.sha256(str(project).lower().encode()).hexdigest()[:6]
        # Short, because a socket path may hold only about 100 characters.
        self.temp = Path(cfg["limits"]["temp_root"] or tempfile.gettempdir()) / f"al-{own}"

    def path(self, branch: str) -> Path:
        return self.root / branch

    def logs(self, item_id: str) -> Path:
        return lc.state_dir(self.project) / "items" / safe_id(item_id)

    # --- temporary files

    def temp_for(self, step_id: str) -> Path:
        folder = self.temp / hashlib.sha256(step_id.encode()).hexdigest()[:6]
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def env(self, item_id: str, temp: Path | None = None) -> dict:
        """For every command, so that a project can label and find what it makes."""
        env = {"AUTOLOOP_PROJECT": safe_id(self.project.name), "AUTOLOOP_ITEM": safe_id(item_id)}
        return {**env, **({k: str(temp) for k in ("TEMP", "TMP", "TMPDIR")} if temp else {})}

    def drop_temp(self, folder: Path | None = None) -> bool:
        """Remove one step's temporary folder, or everything that a crash left. False when in use."""
        folder = folder or self.temp
        if folder.exists():
            shutil.rmtree(folder, onerror=_try_again)
        return not folder.exists()

    # --- disk

    def disk_problem(self) -> str | None:
        need = self.cfg["limits"]["min_free_gb"]
        for name, folder in (("worktrees", self.root), ("state", self.project), ("temporary files", self.temp)):
            free = self.free_gb(folder)
            if free < need:
                return f"only {free:.1f} GB is free for {name} ({folder}); limits.min_free_gb is {need}"
        return None

    @staticmethod
    def free_gb(folder: Path) -> float:
        while not folder.exists():
            folder = folder.parent
        return shutil.disk_usage(folder).free / GB

    def docker_disk(self) -> str | None:
        """Docker's disk file on Windows, when it is larger than the person wants to hear about."""
        limit, home = self.cfg["limits"]["docker_disk_warn_gb"], os.environ.get("LOCALAPPDATA")
        if not limit or not home:
            return None
        for f in (Path(home) / "Docker" / "wsl").glob("**/*.vhdx"):
            size = f.stat().st_size / GB
            if size > limit:
                return (f"Docker's disk file {f} is {size:.0f} GB. Removing images frees space inside it, but it stays "
                        "this large until you stop Docker and compact it")
        return None

    # --- worktrees

    def pending_removals(self, state: dict) -> None:
        """Remove worktrees that were noted for it; one that is still in use is tried again later."""
        for entry in list(state["removals"]):
            path = Path(entry["path"])
            try:
                if (path / ".git").exists() and gw.unsaved(path, set(entry["setup"])):
                    entry["kept"] = "it holds unsaved work"  # somebody works in it after all
                    state["kept"].append(entry)
                else:
                    gw.remove_worktree(self.project, path, set(entry["setup"]))
                    self._empty_parents(path)
            except (OSError, gw.GitError) as exc:
                entry["error"] = str(exc)[:300]
                continue
            state["removals"].remove(entry)

    def _empty_parents(self, path: Path) -> None:
        """The folders that made up the branch's name. The default root is the loop's own, another one is the person's."""
        top = self.root if self.cfg["workspace"]["root"] else self.root.parent.parent
        for p in path.parents:
            if top not in p.parents:
                return
            try:
                p.rmdir()
            except OSError:
                return

    def old_logs(self, state: dict, now: float) -> None:
        """Logs of items that did nothing for limits.keep_logs_days; decisions and measurements stay."""
        limit = now - self.cfg["limits"]["keep_logs_days"] * 86400
        for item_id, st in state["items"].items():
            folder = self.logs(item_id)
            if st.get("touched", now) < limit and st["status"] != "waiting" and folder.exists():
                shutil.rmtree(folder, onerror=_try_again)
        journal = lc.state_dir(self.project) / "journal.jsonl"
        if journal.exists():
            oldest = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(limit))
            lines = journal.read_text(encoding="utf-8").splitlines(keepends=True)
            keep = [x for x in lines if x[8:27] >= oldest or '"event": "decision"' in x]
            if len(keep) < len(lines):
                lc.write_text_atomic(journal, "".join(keep))


def _try_again(func, path, _exc) -> None:
    try:
        os.chmod(path, 0o700)
        func(path)
    except OSError:
        pass  # in use; the caller looks at what is left
