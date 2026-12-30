"""Plan adapters: turn any form of plan into ordered WorkItems.

Sources: openspec changes, Spec Kit features, user stories (markdown or YAML),
markdown checklists (one item per `##` section) and freeform plan text.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover
    yaml = None

CHECK = re.compile(r"^\s*[-*]\s+\[([ xX])\]\s+(.+?)\s*$")
TASK_NUMBER = re.compile(r"([A-Za-z]{0,3}\d[\w.]*)(?=\s)")
MARKER = re.compile(r"(?:[A-Za-z]{0,3}\d[\w.]*\s+)?\[(?:loop:(?P<loop>[A-Za-z0-9][\w-]*)|(?P<person>person))\](?=\s|$)")
BAD_MARKER = re.compile(r"(?:[A-Za-z]{0,3}\d[\w.]*\s+)?\[\s*(?:loop|person)\b", re.I)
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


@dataclass(frozen=True)
class Task:
    line: int            # in the whole file, from 0
    done: bool
    text: str
    group: int
    loop: str | None = None      # [loop:<name>]: the loop runs this command from the config
    person: bool = False         # [person]: only the person can do it

    @property
    def marked(self) -> bool:
        return self.person or self.loop is not None

    @property
    def id(self) -> str:
        """The number that the plan gives it, else its place: what `close` and `reject` take."""
        m = TASK_NUMBER.match(self.text)
        return m.group(1).rstrip(".") if m else f"line-{self.line + 1}"


@dataclass
class TaskList:
    """The tasks of one item, by group: a `##` heading with checkboxes, or all of them."""
    groups: list[str]
    tasks: list[Task]

    def open_in(self, group: int) -> list[Task]:
        return [t for t in self.tasks if t.group == group and not t.done and not t.marked]

    def current(self) -> int | None:
        """The first group with work for a builder."""
        return next((g for g in range(len(self.groups)) if self.open_in(g)), None)

    def marked(self) -> list[Task]:
        return [t for t in self.tasks if t.marked]

    def unknown_commands(self, known) -> list[str]:
        """Problems in the markers. Text from a plan is never run, so a name has to be known."""
        out = [f"task {t.id}: the config has no `task_commands.{t.loop}`" for t in self.marked()
               if t.loop is not None and t.loop not in known]
        ids = [t.id for t in self.marked()]
        out += [f"two marked tasks are numbered {i}; give each its own number" for i in dict.fromkeys(ids) if ids.count(i) > 1]
        return out + [f"task {t.id}: unreadable marker; use `[loop:<name>]` or `[person]` right after the number"
                      for t in self.tasks if BAD_MARKER.match(t.text) and not t.marked]


def read_tasks(text: str, section: str | None = None) -> TaskList:
    lines = text.splitlines()
    first, last = _section_range(lines, section)
    groups, tasks, title = [], [], section or ""
    new_group = True
    for n in range(first, last):
        h = HEADING.match(lines[n])
        if h and len(h.group(1)) == 2 and not section:
            title, new_group = h.group(2).strip(), True
        m = CHECK.match(lines[n])
        if not m:
            continue
        if new_group:
            groups.append(title)
            new_group = False
        marker = MARKER.match(m.group(2))
        tasks.append(Task(n, m.group(1) in "xX", m.group(2), len(groups) - 1,
                          marker.group("loop") if marker else None,
                          bool(marker and marker.group("person"))))
    return TaskList(groups, tasks)


def _section_range(lines: list[str], section: str | None) -> tuple[int, int]:
    if not section:
        return 0, len(lines)
    start, level = None, 0
    for n, line in enumerate(lines):
        m = HEADING.match(line)
        if m and start is not None and len(m.group(1)) <= level:
            return start, n
        if m and start is None and m.group(2).strip() == section:
            start, level = n + 1, len(m.group(1))
    return (start, len(lines)) if start is not None else (0, 0)


def unticked(text: str) -> str:
    """The plan without its ticks and line ends: what an approval is about."""
    return "\n".join(re.sub(r"^(\s*[-*]\s+\[)[xX](\])", r"\1 \2", x.rstrip()) for x in text.splitlines()).strip()


def forbidden_changes(before: str, now: str, group: int | None, section: str | None = None) -> list[str]:
    """What a builder did to the task list besides ticking tasks of its own group."""
    if unticked(before) != unticked(now):
        old, new = ([CHECK.match(x).group(2) for x in t.splitlines() if CHECK.match(x)] for t in (before, now))
        out = [f"task removed or reworded: {t}" for t in old if t not in new]
        out += [f"task added or reworded: {t}" for t in new if t not in old]
        return out or ["the task list was changed or reordered; only ticks may change"]
    was, own = read_tasks(before), {t.line for t in read_tasks(before, section).tasks}
    mine = {t.line: t for t in read_tasks(before, section).tasks}
    out = []
    for a, b in zip(was.tasks, read_tasks(now).tasks):
        if a.done == b.done:
            continue
        t = mine.get(a.line)
        if a.done:
            out.append(f"task unticked: {a.text}")
        elif a.line not in own or t.marked or t.group != group:
            out.append(f"task ticked that this round was not given: {a.text}")
    return out


def tick(text: str, tasks: list[Task]) -> str:
    lines = text.splitlines(keepends=True)
    for t in tasks:
        lines[t.line] = re.sub(r"\[ \]", "[x]", lines[t.line], count=1)
    return "".join(lines)


def keep_ticks(corrected: str, worked_on: str) -> str:
    """The corrected plan, with the tasks ticked that were done and whose text did not change.

    A text that occurs once in both is the same task wherever it stands. One that occurs more often, such as "add
    tests" in every group, is only the same under the same heading, and each tick counts once.
    """
    old, new = read_tasks(worked_on), read_tasks(corrected)
    count = [Counter(t.text for t in x.tasks) for x in (old, new)]

    def key(x: TaskList, t: Task):
        return t.text if all(c[t.text] == 1 for c in count) else (x.groups[t.group], t.text)

    done = Counter(key(old, t) for t in old.tasks if t.done)
    done.subtract(key(new, t) for t in new.tasks if t.done)
    out = []
    for t in new.tasks:
        if not t.done and done[key(new, t)] > 0:
            done[key(new, t)] -= 1
            out.append(t)
    return tick(corrected, out)


def task_status(project: Path, item: WorkItem) -> tuple[int, int, list[str]]:
    """(done, total, open_titles). total == 0 means no checklist (yet)."""
    if not item.tasks_file or not (project / item.tasks_file).exists():
        return 0, 0, []
    tasks = read_tasks((project / item.tasks_file).read_text(encoding="utf-8"), item.section).tasks
    open_ = [t.text for t in tasks if not t.done]
    return len(tasks) - len(open_), len(tasks), open_


# --------------------------------------------------------------------------- adapters

def _include(name: str, spec: dict) -> bool:
    from fnmatch import fnmatchcase
    inc = spec.get("include") or ["*"]
    exc = spec.get("exclude") or []
    return any(fnmatchcase(name, p) for p in inc) and not any(fnmatchcase(name, p) for p in exc)


SOURCES = {"openspec": "openspec", "speckit": "speckit", "story": "stories", "checklist": "checklist", "freeform": "freeform"}


def wanted(item: WorkItem, cfg: dict) -> bool:
    """Does the config still ask for this item, whose plan may be gone from the checkout?"""
    specs = [s for s in cfg.get("plans") or [] if s["type"] == SOURCES[item.kind]]
    if item.kind not in ("openspec", "speckit"):
        return bool(specs) or (item.kind == "freeform" and bool(cfg.get("goal")))
    spec = next((s for s in specs if _include(item.name, s)), None)
    if spec is None:
        return False
    fw = cfg["frameworks"].get(item.kind) or {}
    item.validate_cmd, item.finalize_cmd = fw.get("validate"), _finalize_cmd(spec, fw)
    return True


def _finalize_cmd(spec: dict, fw: dict):
    return fw.get("finalize") if spec["type"] != "openspec" or spec.get("finalize", "archive") == "archive" else None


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
        finalize = _finalize_cmd({"type": "openspec", **spec}, fw)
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


def find(project: Path, cfg: dict, item: WorkItem) -> WorkItem | None:
    """This item as the plans in a folder describe it. That may be an older worktree, without the other sources."""
    own = [{**cfg, "plans": [s], "goal": None} for s in cfg.get("plans") or [] if s["type"] == SOURCES[item.kind]]
    if item.kind == "freeform":
        own.append({**cfg, "plans": []})
    for c in own:
        try:
            hit = next((i for i in discover(project, c) if i.id == item.id), None)
        except SystemExit:  # the file of this source is not there
            continue
        if hit:
            return hit
    return None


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
