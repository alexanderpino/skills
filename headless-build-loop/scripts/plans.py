"""Plan adapters: turn any form of plan into ordered WorkItems.

Sources: openspec changes, Spec Kit features, user stories (markdown or YAML),
markdown checklists (one item per `##` section) and freeform plan text.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover
    yaml = None

CHECK = re.compile(r"^\s*[-*]\s+\[([ xX])\]\s+(.+?)\s*$")
HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
STORY_ID = re.compile(r"\b([A-Z][A-Z0-9]*-\d+|US\d+)\b")
BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?(.+?)\s*$")
GWT = re.compile(r"^\s*(?:[-*]\s+)?\**(given|when|then|and|gegeven|als|wanneer|dan|en)\b", re.I)
LABEL_AC = re.compile(r"accept|acceptatie|\bAC\b|criteria|definition of done", re.I)
LABEL_NOT = re.compile(r"must not|mag niet|niet doen|out of scope|buiten scope|verbod|forbidden|non-goal", re.I)
LABEL_DEP = re.compile(r"^\s*\**(depends on|afhankelijk van|depends)\**\s*:\s*(.+)$", re.I)


@dataclass
class WorkItem:
    id: str
    kind: str
    name: str
    title: str
    context_files: list[str] = field(default_factory=list)
    tasks_file: str | None = None
    section: str | None = None
    acceptance: list[str] = field(default_factory=list)
    constraints: list[str] = field(default_factory=list)
    body: str = ""
    depends_on: list[str] = field(default_factory=list)
    validate_cmd: str | None = None
    finalize_cmd: str | None = None
    prepare_outputs: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    skip_if_complete: bool = True

    def needs_prepare(self, project: Path) -> bool:
        return bool(self.tasks_file) and not (project / self.tasks_file).exists()


def unsafe_names(items: list[WorkItem]) -> list[str]:
    """One error per item whose name cannot be a branch name, a folder and a command argument."""
    return [f"{i.kind} item {i.name!r}: a name may hold only letters, digits, `.`, `_` and `-`, starts "
            "with a letter or digit, holds no `..` and does not end in `.` or `.lock`"
            for i in items if not SAFE_NAME.fullmatch(i.name) or ".." in i.name
            or i.name.endswith((".", ".lock"))]


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:60] or "item"


def rel(project: Path, p: Path) -> str:
    return p.relative_to(project).as_posix()


# --------------------------------------------------------------------------- tasks

def section_lines(text: str, section: str | None) -> list[str]:
    lines = text.splitlines()
    if not section:
        return lines
    out, inside, level = [], False, 0
    for line in lines:
        m = HEADING.match(line)
        if m:
            if inside and len(m.group(1)) <= level:
                break
            if not inside and m.group(2).strip() == section:
                inside, level = True, len(m.group(1))
                continue
        if inside:
            out.append(line)
    return out


def parse_tasks(text: str, section: str | None = None) -> list[tuple[bool, str]]:
    tasks = []
    for line in section_lines(text, section):
        m = CHECK.match(line)
        if m:
            tasks.append((m.group(1) in "xX", m.group(2)))
    return tasks


def task_status(project: Path, item: WorkItem) -> tuple[int, int, list[str]]:
    """(done, total, open_titles). total == 0 means no checklist (yet)."""
    if not item.tasks_file or not (project / item.tasks_file).exists():
        return 0, 0, []
    tasks = parse_tasks((project / item.tasks_file).read_text(encoding="utf-8"), item.section)
    open_ = [t for d, t in tasks if not d]
    return len(tasks) - len(open_), len(tasks), open_


# --------------------------------------------------------------------------- adapters

def _include(name: str, spec: dict) -> bool:
    from fnmatch import fnmatchcase
    inc = spec.get("include") or ["*"]
    exc = spec.get("exclude") or []
    return any(fnmatchcase(name, p) for p in inc) and not any(fnmatchcase(name, p) for p in exc)


def from_openspec(project: Path, spec: dict, fw: dict) -> list[WorkItem]:
    root = project / spec.get("path", "openspec") / "changes"
    items = []
    if not root.is_dir():
        return items
    for d in sorted(p for p in root.iterdir() if p.is_dir() and p.name != "archive"):
        if not _include(d.name, spec):
            continue
        ctx = [rel(project, d / f) for f in ("proposal.md", "design.md") if (d / f).exists()]
        ctx += [rel(project, p) for p in sorted((d / "specs").rglob("*.md"))] if (d / "specs").is_dir() else []
        title = d.name
        if (d / "proposal.md").exists():
            for line in (d / "proposal.md").read_text(encoding="utf-8").splitlines():
                m = HEADING.match(line)
                if m:
                    title = m.group(2)
                    break
        finalize = fw.get("finalize") if spec.get("finalize", "archive") == "archive" else None
        items.append(WorkItem(
            id=f"openspec/{d.name}", kind="openspec", name=d.name, title=title,
            context_files=ctx, tasks_file=rel(project, d / "tasks.md"),
            depends_on=list(spec.get("depends_on", {}).get(d.name, [])),
            validate_cmd=fw.get("validate"), finalize_cmd=finalize,
            prepare_outputs=[rel(project, d / "tasks.md")],
            skip_if_complete=bool(spec.get("skip_complete", False))))
    return items


SPECKIT_DOCS = ("spec.md", "plan.md", "data-model.md", "research.md", "quickstart.md")


def from_speckit(project: Path, spec: dict, fw: dict) -> list[WorkItem]:
    root = project / spec.get("path", "specs")
    items = []
    if not root.is_dir():
        return items
    for d in sorted(p for p in root.iterdir() if p.is_dir() and (p / "spec.md").exists()):
        if not _include(d.name, spec):
            continue
        ctx = [rel(project, d / f) for f in SPECKIT_DOCS if (d / f).exists()]
        if (d / "contracts").is_dir():
            ctx += [rel(project, p) for p in sorted((d / "contracts").rglob("*")) if p.is_file()]
        outputs = [rel(project, d / "tasks.md")]
        if not (d / "plan.md").exists():
            outputs.insert(0, rel(project, d / "plan.md"))
        notes = []
        if (d / "checklists").is_dir():
            for cl in sorted((d / "checklists").glob("*.md")):
                open_ = [t for done, t in parse_tasks(cl.read_text(encoding="utf-8")) if not done]
                if open_:
                    notes.append(f"{rel(project, cl)} has {len(open_)} unchecked requirement-quality items")
        title = d.name
        for line in (d / "spec.md").read_text(encoding="utf-8").splitlines():
            m = HEADING.match(line)
            if m:
                title = m.group(2)
                break
        items.append(WorkItem(
            id=f"speckit/{d.name}", kind="speckit", name=d.name, title=title,
            context_files=ctx, tasks_file=rel(project, d / "tasks.md"),
            depends_on=list(spec.get("depends_on", {}).get(d.name, [])),
            validate_cmd=fw.get("validate"), finalize_cmd=fw.get("finalize"),
            prepare_outputs=outputs, notes=notes,
            skip_if_complete=bool(spec.get("skip_complete", True))))
    return items


def _story_from_mapping(s: dict) -> dict:
    parts = []
    for key, label in (("as_a", "As a"), ("i_want", "I want"), ("so_that", "so that")):
        if s.get(key):
            parts.append(f"{label} {s[key]}")
    body = s.get("story") or s.get("description") or ", ".join(parts)
    cons = list(s.get("must_not") or []) + [f"Out of scope: {x}" for x in s.get("out_of_scope") or []] \
        + list(s.get("constraints") or [])
    return {"sid": str(s.get("id") or slug(s.get("title", body))), "title": s.get("title") or body[:80],
            "body": body, "acceptance": [str(a) for a in s.get("acceptance") or []],
            "constraints": [str(c) for c in cons], "depends_on": [str(d) for d in s.get("depends_on") or []]}


def _stories_from_markdown(text: str) -> list[dict]:
    stories, cur, bucket = [], None, "body"
    for line in text.splitlines():
        h = HEADING.match(line)
        if h:
            title = h.group(2).strip()
            sid = STORY_ID.search(title)
            if sid or (cur is None and re.search(r"\b(as an?|als)\b", title, re.I)):
                cur = {"sid": sid.group(1) if sid else slug(title), "title": title, "body": "",
                       "acceptance": [], "constraints": [], "depends_on": []}
                stories.append(cur)
                bucket = "body"
                continue
            if cur is not None:
                bucket = "acceptance" if LABEL_AC.search(title) else \
                    "constraints" if LABEL_NOT.search(title) else "body"
                continue
        if cur is None:
            continue
        dep = LABEL_DEP.match(line)
        if dep:
            cur["depends_on"] += [x.strip() for x in re.split(r"[,;]", dep.group(2)) if x.strip()]
            continue
        stripped = line.strip().strip("*_ ")
        if stripped.endswith(":") and len(stripped) < 60:
            bucket = "acceptance" if LABEL_AC.search(stripped) else \
                "constraints" if LABEL_NOT.search(stripped) else "body"
            continue
        b = BULLET.match(line)
        if bucket != "constraints" and re.match(r"^\s*(?:[-*]\s+)?\**(given|gegeven|scenario)\b", line, re.I):
            bucket = "acceptance"  # a Gherkin scenario starts the acceptance part
        if bucket == "acceptance" and GWT.match(line):
            cur["acceptance"].append(line.strip().lstrip("-* ").strip())
        elif b and bucket in ("acceptance", "constraints"):
            cur[bucket].append(b.group(1))
        elif stripped:
            cur["body"] += (" " if cur["body"] else "") + stripped
    return stories


def from_stories(project: Path, spec: dict, tracking: str) -> list[WorkItem]:
    path = project / spec["file"]
    if not path.exists():
        raise SystemExit(f"stories file not found: {spec['file']}")
    text = path.read_text(encoding="utf-8")
    if path.suffix in (".yaml", ".yml"):
        data = yaml.safe_load(text) if yaml else None
        raw = data.get("stories", []) if isinstance(data, dict) else (data or [])
        stories = [_story_from_mapping(s) for s in raw]
    else:
        stories = _stories_from_markdown(text)
    items = []
    for s in stories:
        t = f"{tracking}/story-{slug(s['sid'])}/tasks.md"
        items.append(WorkItem(
            id=f"story/{s['sid']}", kind="story", name=s["sid"], title=s["title"],
            context_files=[spec["file"]], tasks_file=t, acceptance=s["acceptance"],
            constraints=s["constraints"], body=s["body"], depends_on=s["depends_on"],
            prepare_outputs=[t], skip_if_complete=bool(spec.get("skip_complete", True)),
            notes=[] if s["acceptance"] else ["story has no acceptance criteria - critics judge against the story text only"]))
    return items


def from_checklist(project: Path, spec: dict) -> list[WorkItem]:
    path = project / spec["file"]
    if not path.exists():
        raise SystemExit(f"checklist file not found: {spec['file']}")
    text = path.read_text(encoding="utf-8")
    sections = []
    for line in text.splitlines():
        m = HEADING.match(line)
        if m and len(m.group(1)) == 2:
            sections.append(m.group(2).strip())
    sections = [s for s in sections if parse_tasks(text, s)]
    items, prev = [], None
    if not sections:
        sections = [None]
    for s in sections:
        name = slug(s) if s else slug(Path(spec["file"]).stem)
        it = WorkItem(id=f"checklist/{name}", kind="checklist", name=name, title=s or spec["file"],
                      context_files=[spec["file"]], tasks_file=spec["file"], section=s,
                      skip_if_complete=bool(spec.get("skip_complete", True)))
        if prev and spec.get("sequential", True):
            it.depends_on.append(prev)
        items.append(it)
        prev = it.id
    return items


def from_freeform(project: Path, spec: dict | None, tracking: str, goal: str | None = None) -> list[WorkItem]:
    if goal is not None:
        name, body, ctx = "goal", goal, []
    else:
        path = project / spec["file"]
        if not path.exists():
            raise SystemExit(f"plan file not found: {spec['file']}")
        name, body, ctx = slug(Path(spec["file"]).stem), "", [spec["file"]]
    t = f"{tracking}/plan-{name}/tasks.md"
    return [WorkItem(id=f"plan/{name}", kind="freeform", name=name,
                     title=(goal[:80] if goal else spec["file"]), context_files=ctx, body=body,
                     tasks_file=t, prepare_outputs=[t])]


# --------------------------------------------------------------------------- roadmap

def discover(project: Path, cfg: dict) -> list[WorkItem]:
    items: list[WorkItem] = []
    tracking = cfg.get("tracking_dir", "autoloop-plans")
    for spec in cfg.get("plans") or []:
        t = spec["type"]
        if t == "openspec":
            items += from_openspec(project, spec, cfg["frameworks"]["openspec"])
        elif t == "speckit":
            items += from_speckit(project, spec, cfg["frameworks"]["speckit"])
        elif t == "stories":
            items += from_stories(project, spec, tracking)
        elif t == "checklist":
            items += from_checklist(project, spec)
        elif t == "freeform":
            items += from_freeform(project, spec, tracking)
    if cfg.get("goal"):
        items += from_freeform(project, None, tracking, goal=str(cfg["goal"]))
    return items


def resolve_ref(ref: str, items: list[WorkItem], context: str, finished: set[str] = frozenset()) -> str:
    """Full item id for `ref`. Items already finished in an earlier run (an archived
    OpenSpec change, say) are no longer discovered but still resolve."""
    ids = [i.id for i in items] + sorted(finished)
    if ref in ids:
        return ref
    hits = sorted({i for i in ids if i.split("/", 1)[1] == ref})
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise SystemExit(f"{context}: unknown work item {ref!r} (known: {', '.join(ids)})")
    raise SystemExit(f"{context}: {ref!r} is ambiguous ({', '.join(hits)}) - use the full id")


def order(items: list[WorkItem], roadmap: dict, finished: set[str] = frozenset()) -> list[WorkItem]:
    """Stable topological order: roadmap.order first, then discovery order.
    Dependencies on `finished` ids count as satisfied."""
    by_id = {i.id: i for i in items}
    for it in items:
        it.depends_on = [resolve_ref(d, items, f"{it.id} depends_on", finished) for d in it.depends_on]
    for ref, deps in (roadmap.get("depends_on") or {}).items():
        rid_t = resolve_ref(ref, items, "roadmap.depends_on", finished)
        if rid_t not in by_id:
            continue  # already finished
        tgt = by_id[rid_t]
        for d in deps or []:
            rid = resolve_ref(d, items, f"roadmap.depends_on[{ref}]", finished)
            if rid not in tgt.depends_on:
                tgt.depends_on.append(rid)
    rank = {}
    for n, ref in enumerate(roadmap.get("order") or []):
        rank[resolve_ref(ref, items, "roadmap.order", finished)] = n
    base = len(rank)
    prio = {it.id: rank.get(it.id, base + k) for k, it in enumerate(items)}

    done, out = set(finished), []
    remaining = sorted(items, key=lambda i: prio[i.id])
    while remaining:
        ready = [i for i in remaining if all(d in done for d in i.depends_on)]
        if not ready:
            raise SystemExit("roadmap has a dependency cycle between: "
                             + ", ".join(i.id for i in remaining))
        nxt = ready[0]
        out.append(nxt)
        done.add(nxt.id)
        remaining.remove(nxt)
    return out
