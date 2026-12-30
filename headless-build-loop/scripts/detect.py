"""What work a project holds, found without a model: for a first run without an instruction."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import config as cf
import plans as pl

CHECKLISTS = ("ROADMAP.md", "TODO.md", "docs/roadmap.md", "docs/ROADMAP.md", "TASKS.md")
STORIES = ("docs/stories.md", "stories.md", "docs/stories.yaml", "stories.yaml")
FRONT = re.compile(r"\A---\r?\n(.*?)\r?\n---", re.S)


def detect(project: Path) -> dict:
    """Sources with their open items in order, a config for them, and what to ask the person."""
    found = {"config": (project / cf.CONFIG_NAME).exists(), "git": _git(project), "sources": [], "suggested": {}}
    plans, roadmap = [], {"order": [], "depends_on": {}}
    changes = pl.from_openspec(project, {}, {})
    known = {c.name for c in changes} | {re.sub(r"^\d{4}-\d\d-\d\d-", "", p.name) for p in (project / "openspec/changes/archive").glob("*")}
    changes = [c for c in changes if not c.tasks_file or not _all_done(project, c)] or changes
    if changes:
        plans.append({"type": "openspec"})
        ids = [c.name for c in changes]
        needs, folder = _roadmap_needs(project)
        if needs is not None:
            roadmap["depends_on"] = {i: [n for n in _reach(i, needs, set(ids))] for i in ids if i in needs}
            roadmap["depends_on"] = {k: v for k, v in roadmap["depends_on"].items() if v}
            ready = sorted(set(needs) - known)
            found["roadmap"] = {"folder": folder, "without_a_change": ready,
                                "note": "the loop builds OpenSpec changes that exist; propose the others with the roadmap first"}
        ordered = [i.name for i in pl.order(changes, roadmap)]
        roadmap["order"] = ordered
        found["sources"].append({"type": "openspec", "items": ordered})
    speckit = [i for i in pl.from_speckit(project, {}, {}) if not _all_done(project, i)]
    if speckit:
        plans.append({"type": "speckit"})
        found["sources"].append({"type": "speckit", "items": [i.name for i in speckit]})
    for name in CHECKLISTS:
        if (project / name).is_file():
            items = [i for i in pl.from_checklist(project, {"file": name}) if not _all_done(project, i)]
            if any(pl.task_status(project, i)[1] for i in items):
                plans.append({"type": "checklist", "file": name})
                found["sources"].append({"type": "checklist", "file": name, "items": [i.title for i in items]})
                break
    for name in STORIES:
        if (project / name).is_file():
            plans.append({"type": "stories", "file": name})
            found["sources"].append({"type": "stories", "file": name,
                                     "items": [i.name for i in pl.from_stories(project, {"file": name}, "autoloop-plans")]})
            break
    if plans:
        found["suggested"] = {"plans": plans, "roadmap": roadmap}
    n = len(found["sources"])
    found["ask"] = ("confirm the items and their order" if n == 1 else "which of these sources to build, and in which order" if n
                    else "what to build: nothing was found that holds open work")
    return found


def _git(project: Path) -> bool:
    return subprocess.run(["git", "rev-parse"], cwd=project, capture_output=True).returncode == 0


def _all_done(project: Path, item: pl.WorkItem) -> bool:
    done, total, _ = pl.task_status(project, item)
    return bool(total) and done == total


def _roadmap_needs(project: Path) -> tuple[dict[str, list[str]] | None, str]:
    """`needs` per item of an openspec-roadmap folder: one Markdown file per item."""
    folder = project / "roadmap"
    if not (folder / "config.yaml").is_file() or cf.yaml is None:
        return None, ""
    data = cf.yaml.safe_load((folder / "config.yaml").read_text(encoding="utf-8")) or {}
    folder = project / str(data.get("items_dir") or "roadmap")
    needs = {}
    for f in sorted(folder.glob("*.md")):
        m = FRONT.match(f.read_text(encoding="utf-8"))
        try:
            front = cf.yaml.safe_load(m.group(1)) if m else None
        except cf.yaml.YAMLError:
            continue
        if isinstance(front, dict) and front.get("state") not in ("dropped", "parked"):
            raw = front.get("needs") or []
            needs[f.stem] = [str(n).strip() for n in (raw if isinstance(raw, list) else str(raw).split(","))]
    return needs, folder.relative_to(project).as_posix()


def _reach(item: str, needs: dict[str, list[str]], existing: set[str]) -> list[str]:
    """The changes an item needs, also through roadmap items that have no change."""
    out, todo, seen = [], list(needs.get(item, [])), {item}
    while todo:
        n = todo.pop(0)
        if n in seen:
            continue
        seen.add(n)
        if n in existing:
            out.append(n)
        else:
            todo += needs.get(n, [])
    return out
