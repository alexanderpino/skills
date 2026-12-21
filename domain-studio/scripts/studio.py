#!/usr/bin/env python3
"""studio.py - build and check an agent studio from one spec, .studio/studio.toml.

Run it from the domain-studio skill folder with --root <project>; nothing is copied into the
project. In each generated Markdown file it owns the frontmatter and the text between
`<!-- studio:begin NAME -->` and `<!-- studio:end NAME -->`; every other line is the author's.
A check that looked at nothing prints NOT CHECKED and fails. Python 3.11+, standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

SCHEMA = 1
SPEC_PATH = ".studio/studio.toml"
MANIFEST_PATH = ".studio/manifest.json"
NAME_RE = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")
PLACEHOLDER_RE = re.compile(r"\{([a-z_]+)\}")
SKILL_KINDS = ("setup", "authoring", "review", "gate", "pipeline", "planning", "utility")
VERDICT_KINDS = ("review", "gate")
COLLABORATION = ("ask-first", "scoped")
# https://code.claude.com/docs/en/hooks.md, checked 2026-11-19
EVENTS = set("""SessionStart Setup UserPromptSubmit UserPromptExpansion PreToolUse PermissionRequest
PermissionDenied PostToolUse PostToolUseFailure PostToolBatch Notification MessageDisplay SubagentStart
SubagentStop TaskCreated TaskCompleted Stop StopFailure TeammateIdle InstructionsLoaded ConfigChange CwdChanged
DirectoryAdded FileChanged WorktreeCreate WorktreeRemove PreCompact PostCompact PreModelSwitch PostModelSwitch
Elicitation ElicitationResult SessionEnd""".split())
STUB_MD = "<!-- STUB"
STUB_SH = "# STUB"
KERNEL_HOOKS = (
    ("session-start.sh", "SessionStart", ""),
    ("guard-write.sh", "PreToolUse", "Write|Edit|Bash"),
    ("log-agent.sh", "SubagentStart", ""),
    ("log-agent.sh", "SubagentStop", ""),
)
KERNEL_DOCS = ("checks.md", "checkpoint.md", "extending.md")
RESERVED_DOCS = ("roster", "coordination", "rules-by-path", "workflows", "config", "escalation",
                 "artefacts", "library", "checks", "checkpoint", "extending")
SCRIPT_LANGUAGES = ("sh", "py")
INDEX_IMPORT = re.compile(r"^@AGENTS\.md\s*$", re.M)
BLOCK_RE = re.compile(r"<!-- studio:begin ([\w-]+) -->\n.*?<!-- studio:end \1 -->", re.S)
BODY_KINDS = ("agent", "rule", "skill", "gate", "template", "pack", "reference")
BASIS_HELP = ("say where it comes from (`user`, `repo`, `source:<url or path>`, "
              "or `model` when nothing confirms it)")


class SpecError(Exception):
    pass


class Spec:
    def __init__(self, data: dict):
        self.d = data
        s = data.get("studio", {})
        self.name = s.get("name", "")
        self.domain = s.get("domain", "")
        self.collaboration = s.get("collaboration", "ask-first")
        self.not_assessed = s.get("not_assessed", "NOT ASSESSED")
        self.index_budget = int(s.get("index_budget_kb", 20)) * 1000
        self.listing_budget = int(s.get("listing_budget_kb", 16)) * 1000
        self.checkpoint = s.get("checkpoint", ".studio/session/active.md")
        self.config = s.get("config", "project.toml")
        self.tiers = data.get("models", {}).get("tier", {})
        self.ladder = data.get("models", {}).get("ladder", [])
        v = data.get("variants", {})
        self.axis = v.get("axis", "")
        self.columns = v.get("columns", [])
        self.variant_rows = v.get("row", [])

    def rows(self, key: str) -> list[dict]:
        return self.d.get(key, [])

    def by(self, key: str, name_key: str = "name") -> dict[str, dict]:
        return {r.get(name_key, ""): r for r in self.rows(key)}

    def expand(self, path: str) -> list[str]:
        """One path per variant row; a path without placeholders is itself."""
        if not PLACEHOLDER_RE.search(path):
            return [path]
        out = []
        for row in self.variant_rows:
            p = PLACEHOLDER_RE.sub(lambda m: str(row.get(m.group(1), m.group(0))), path)
            p = re.sub(r"^\./", "", p)
            if p not in out:
                out.append(p)
        return out or [path]

    def choices(self, key: str) -> list[str] | None:
        if key and key == self.axis:
            return [r.get("name", "") for r in self.variant_rows]
        knob = self.by("knob", "key").get(key)
        return list(knob.get("values", [])) if knob else None


def load(root: Path) -> Spec:
    path = Path(root) / SPEC_PATH
    if not path.exists():
        raise SpecError(f"{SPEC_PATH} not found under {root}: run `init` first")
    try:
        return Spec(tomllib.loads(path.read_text(encoding="utf-8")))
    except tomllib.TOMLDecodeError as e:
        raise SpecError(f"{SPEC_PATH}: {e}") from e


@dataclass
class Finding:
    level: str   # ERROR | WARN | NOTE
    code: str
    where: str
    message: str

    def __str__(self) -> str:
        return f"{self.level:5} {self.code:22} {self.where}: {self.message}"


class Report:
    def __init__(self):
        self.findings: list[Finding] = []
        self.counts: dict[str, int] = {}

    def add(self, level, code, where, message):
        self.findings.append(Finding(level, code, where, message))

    def err(self, code, where, message):
        self.add("ERROR", code, where, message)

    def emit(self) -> int:
        """Print the counts and findings; 1 when a check found nothing to look at or an error."""
        for what, n in self.counts.items():
            print(f"{what}: {n} checked" if n else f"{what}: NOT CHECKED - none found")
        for f in self.findings:
            print(f)
        return int(not all(self.counts.values()) or any(f.level == "ERROR" for f in self.findings))


def static_prefix(glob: str) -> str:
    """The folders of a glob before its first wildcard."""
    parts = glob.split("/")
    wild = [i for i, s in enumerate(parts) if any(c in s for c in "*?[") or (s.startswith("{") and "," in s)]
    return "/".join(parts[:wild[0] if wild else len(parts)])


REQUIRED = {
    "agent": ("title", "department", "description", "tools"), "artefact": ("path",), "gate": ("decides",),
    "pack": ("summary",), "doc": ("topic",), "script": ("purpose",), "skill": ("description",),
    "omitted": ("title", "reason"), "protect": ("paths", "message"), "assumption": ("claim", "basis"),
}
OWNED = (("area", "path"), ("artefact", "id"), ("rule", "name"), ("pack", "name"), ("doc", "name"),
         ("gate", "id"))


def validate(spec: Spec) -> Report:
    r = Report()
    if spec.d.get("schema") != SCHEMA:
        r.err("schema", SPEC_PATH, f"schema must be {SCHEMA}")
    for key in ("name", "domain"):
        if not spec.d.get("studio", {}).get(key):
            r.err("studio-key", "[studio]", f"`{key}` is empty")
    if spec.collaboration not in COLLABORATION:
        r.err("studio-key", "[studio]", f"collaboration must be one of {', '.join(COLLABORATION)}")
    for t in spec.ladder:
        if t not in spec.tiers:
            r.err("model-ladder", "[models]", f"ladder names `{t}`, which has no [models.tier.{t}]")
    for t, row in spec.tiers.items():
        if not row.get("model"):
            r.err("model-tier", f"[models.tier.{t}]", "`model` is empty")
        if t not in spec.ladder:
            r.err("model-ladder", f"[models.tier.{t}]", "not in `ladder`, so it has no place in the escalation order")
    for row in spec.variant_rows:
        for col in spec.columns:
            if col not in row:
                r.err("variant-column", f"[[variants.row]] {row.get('name', '?')}", f"`{col}` is missing")

    def names(key, name_key="name"):
        seen = set()
        for row in spec.rows(key):
            n = row.get(name_key, "")
            if not NAME_RE.match(n):
                r.err("name", f"[[{key}]] {n or '?'}", f"`{name_key}` must be kebab-case")
            if n in seen:
                r.err("duplicate", f"[[{key}]] {n}", f"`{n}` appears twice")
            seen.add(n)
        return seen

    def placeholders(where, path):
        for m in PLACEHOLDER_RE.finditer(path):
            if m.group(1) not in spec.columns:
                r.err("placeholder", where, f"`{{{m.group(1)}}}` is not a [variants] column")

    def when(where, value):
        key, _, values = value.partition("=")
        choices = spec.choices(key.strip()) if values else None
        if value and choices is None:
            r.err("when", where, f"`{value}`: write `key=value`, where key is the variant axis or a knob")
        for v in [v.strip() for v in values.split("|")] if choices is not None else []:
            if v not in choices:
                r.err("when", where, f"`{v}` is not a value of `{key.strip()}`")

    def verdicts(where, values):
        if spec.not_assessed not in values:
            r.err("verdict-not-assessed", where,
                  f"verdicts must include `{spec.not_assessed}`: without it, 'could not look' is reported as a result")

    agents, phases, gates = names("agent"), names("phase", "id"), names("gate", "id")
    artefacts, skills = names("artefact", "id"), names("skill")
    for key in ("rule", "pack", "doc", "script"):
        names(key)
    names("knob", "key")
    names("hook")
    for key, fields in REQUIRED.items():
        for row in spec.rows(key):
            where = f"[[{key}]] {row.get('name', row.get('id', ''))}".rstrip()
            for f in fields:
                if not row.get(f):
                    r.err(f"{key}-key", where, f"`{f}` is empty")

    amap = spec.by("agent")
    for a in spec.rows("agent"):
        where = f"[[agent]] {a.get('name', '?')}"
        if not a.get("basis"):
            r.err("agent-basis", where, f"`basis` is empty: {BASIS_HELP}")
        if a.get("model_tier") not in spec.tiers:
            r.err("agent-model-tier", where, f"`{a.get('model_tier')}` is not a [models.tier]")
        when(where, a.get("when", ""))
        tier, boss = a.get("tier"), a.get("reports_to", "")
        if not isinstance(tier, int) or tier < 1:
            r.err("agent-tier", where, "`tier` must be 1 or more")
        elif tier == 1:
            if boss:
                r.err("agent-reports-to", where, "a tier 1 role reports to nobody")
            if not a.get("decides"):
                r.err("agent-decides", where, "a tier 1 role needs `decides`: the kind of conflict it settles")
        elif boss not in amap:
            r.err("agent-reports-to", where, f"reports to `{boss}`, which is not a role")
        elif not amap[boss].get("tier", 99) < tier:
            r.err("agent-reports-to", where, f"reports to `{boss}`, which is not in a higher tier")
    r.counts["agents"] = len(spec.rows("agent"))

    for key, name_key in OWNED:
        for x in spec.rows(key):
            where = f"[[{key}]] {x.get(name_key, '?')}"
            if x.get("owner") not in agents:
                r.err("owner", where, f"owner `{x.get('owner')}` is not a role")
            if key in ("rule", "pack", "doc") or (key == "artefact" and x.get("sections")):
                if not x.get("basis"):
                    r.err("basis", where, f"`basis` is empty: {BASIS_HELP}")
            for path in [x.get("path", ""), *x.get("paths", [])]:
                placeholders(where, path)
    r.counts["areas"] = len(spec.rows("area"))
    for p in spec.rows("phase"):
        if p.get("exit_gate") and p["exit_gate"] not in gates:
            r.err("phase-gate", f"[[phase]] {p.get('id')}", f"exit gate `{p['exit_gate']}` is not a gate")
    for g in spec.rows("gate"):
        verdicts(f"[[gate]] {g.get('id', '?')}", g.get("verdicts", []))
    for a in spec.rows("artefact"):
        if a.get("phase") not in phases:
            r.err("phase", f"[[artefact]] {a.get('id', '?')}", f"phase `{a.get('phase')}` is not a phase")
    for rule in spec.rows("rule"):
        where = f"[[rule]] {rule.get('name', '?')}"
        if not rule.get("paths"):
            r.err("rule-key", where, "`paths` is empty: a rule without paths loads in every session")
        when(where, rule.get("when", ""))
    r.counts["rules"] = len(spec.rows("rule"))
    for p in spec.rows("pack"):
        if not NAME_RE.match(p.get("set", "")):
            r.err("name", f"[[pack]] {p.get('name', '?')}", "`set` must be kebab-case")
    for d in spec.rows("doc"):
        if d.get("name") in RESERVED_DOCS:
            r.err("doc-reserved", f"[[doc]] {d.get('name')}", "that name is taken by a generated document")

    for sc in spec.rows("script"):
        where = f"[[script]] {sc.get('name', '?')}"
        if sc.get("language", "sh") not in SCRIPT_LANGUAGES:
            r.err("script-key", where, f"language must be one of {', '.join(SCRIPT_LANGUAGES)}")
        for n in sc.get("used_by", []):
            if n not in skills:
                r.err("script-ref", where, f"used_by: `{n}` is not a skill")
    pack_sets = {p.get("set", "") for p in spec.rows("pack")}
    for s in spec.rows("skill"):
        where = f"[[skill]] {s.get('name', '?')}"
        if s.get("kind") not in SKILL_KINDS:
            r.err("skill-kind", where, f"kind must be one of {', '.join(SKILL_KINDS)}")
        if s.get("phase") and s["phase"] not in phases:
            r.err("phase", where, f"phase `{s['phase']}` is not a phase")
        if s.get("invocation", "user") not in ("user", "model"):
            r.err("skill-key", where, "invocation must be `user` or `model`")
        for key, known, what in (("agents", agents, "role"), ("gates", gates, "gate"), ("packs", pack_sets, "pack set"),
                                 ("consumes", artefacts, "artefact"), ("produces", artefacts, "artefact")):
            for n in s.get(key, []):
                if n not in known:
                    r.err("skill-ref", where, f"{key}: `{n}` is not a {what}")
        for key in s.get("reads", []):
            if spec.choices(key) is None:
                r.err("skill-ref", where, f"reads: `{key}` is neither a knob nor the variant axis")
        if s.get("kind") in VERDICT_KINDS:
            verdicts(where, s.get("verdicts", []))
    r.counts["skills"] = len(spec.rows("skill"))

    for k in spec.rows("knob"):
        where = f"[[knob]] {k.get('key', '?')}"
        if k.get("default") not in k.get("values", []):
            r.err("knob-default", where, f"default `{k.get('default')}` is not one of its values")
        if k.get("writer") not in skills:
            r.err("knob-writer", where, f"writer `{k.get('writer')}` is not a skill: "
                  "a key nothing writes keeps its default on every project")
    for h in spec.rows("hook"):
        if h.get("event") not in EVENTS:
            r.err("hook-event", f"[[hook]] {h.get('name', '?')}", f"`{h.get('event')}` is not a hook event")
    return r


def chain(spec: Spec, name: str) -> list[str]:
    amap, out = spec.by("agent"), []
    while name and name in amap and name not in out:
        out.append(name)
        name = amap[name].get("reports_to", "")
    return out


def coverage(spec: Spec) -> list[Finding]:
    out: list[Finding] = []

    def note(code, where, message):
        out.append(Finding("NOTE", code, where, message))

    areas = spec.rows("area")

    def area_of(path):
        prefix = static_prefix(path)
        if not prefix:
            return "cross-cutting"
        hits = [a for a in areas if f"{prefix}/".startswith(a.get("path", "").rstrip("/") + "/")]
        return max(hits, key=lambda a: len(a["path"])) if hits else None

    for a in spec.rows("artefact"):
        if area_of(a.get("path", "")) is None:
            note("outside-area", f"artefact {a['id']}", f"`{a['path']}` is in no [[area]]: nobody owns that place")
    seen: dict[str, str] = {}
    for rule in spec.rows("rule"):
        for p in rule.get("paths", []):
            area = area_of(p)
            if area is None:
                note("outside-area", f"rule {rule['name']}", f"`{p}` is in no [[area]]")
            elif area != "cross-cutting" and area["owner"] not in chain(spec, rule.get("owner", "")):
                note("rule-owner", f"rule {rule['name']}",
                     f"owner `{rule.get('owner')}` does not report up to `{area['owner']}`, who owns `{area['path']}`")
            if p in seen and seen[p] != rule["name"]:
                note("rule-overlap", f"rule {rule['name']}", f"`{p}` is also matched by `{seen[p]}`")
            seen.setdefault(p, rule["name"])

    skills = spec.rows("skill")
    produced = {a for s in skills for a in s.get("produces", [])}
    reviewed = {a for s in skills if s.get("kind") in VERDICT_KINDS for a in s.get("consumes", [])}
    for a in spec.rows("artefact"):
        if a["id"] not in produced:
            note("artefact-unproduced", f"artefact {a['id']}", "no skill produces it")
        if a["id"] not in reviewed:
            note("artefact-unreviewed", f"artefact {a['id']}", "no review or gate skill consumes it")

    used_gates = {g for s in skills for g in s.get("gates", [])}
    for g in spec.rows("gate"):
        if g["id"] not in used_gates:
            note("gate-unused", f"gate {g['id']}", "no skill runs it")
    for p in spec.rows("phase"):
        if not p.get("exit_gate"):
            note("phase-no-gate", f"phase {p['id']}", "has no exit gate: nothing decides when it is over")
        if not any(s.get("phase") == p["id"] for s in skills):
            note("phase-no-skill", f"phase {p['id']}", "has no skill")

    read = {k for s in skills for k in s.get("reads", [])}
    for k in spec.rows("knob"):
        if k["key"] not in read:
            note("knob-unread", f"knob {k['key']}", "no skill reads it, so changing it changes nothing")
    if spec.axis and spec.axis not in read:
        note("knob-unread", f"variant axis {spec.axis}", "no skill reads it")

    busy = {x.get("owner") for key in ("area", "artefact", "rule", "gate", "pack", "doc") for x in spec.rows(key)}
    busy |= {a for s in skills for a in s.get("agents", [])}
    busy |= {a.get("reports_to") for a in spec.rows("agent")}
    for a in spec.rows("agent"):
        if a["name"] not in busy:
            note("role-idle", f"agent {a['name']}", "owns nothing, leads nobody and no skill uses it")
        if a.get("basis") == "model":
            note("role-unsourced", f"agent {a['name']}",
                 f"`{a.get('title')}` rests on model knowledge only: no source or person confirms the role exists")

    used_sets = {n for s in skills for n in s.get("packs", [])}
    for name in sorted({p.get("set", "") for p in spec.rows("pack")} - used_sets):
        note("pack-unused", f"pack set {name}", "no skill reads it, so the knowledge is never applied")
    for sc in spec.rows("script"):
        if not sc.get("used_by"):
            note("script-unused", f"script {sc['name']}", "no skill runs it")
    for key, name_key in (("rule", "name"), ("artefact", "id"), ("pack", "name"), ("doc", "name")):
        for row in spec.rows(key):
            if row.get("basis") == "model":
                note("content-unsourced", f"{key} {row[name_key]}",
                     "its content rests on model knowledge only: no source or person confirms it")

    by_dept: dict[str, list[dict]] = {}
    for a in spec.rows("agent"):
        by_dept.setdefault(a.get("department", ""), []).append(a)
    for dept, members in by_dept.items():
        inside_dept = {m["name"] for m in members}
        leads = [m["name"] for m in members if m.get("reports_to") not in inside_dept]
        if len(leads) != 1 and min(m.get("tier", 9) for m in members) > 1:
            note("department-lead", f"department {dept}", f"needs exactly one lead; has {len(leads)}: {', '.join(leads)}")

    for a in spec.rows("assumption"):
        if a.get("basis") == "model":
            note("assumption-unsourced", "assumption", a.get("claim", ""))
    return out


@dataclass
class Item:
    path: str
    kind: str
    frontmatter: str | None = None
    blocks: dict[str, str] = field(default_factory=dict)
    body: str = ""                 # for a new Markdown file: text after the frontmatter
    content: str = ""              # raw files: the whole file
    raw: bool = False              # the script owns the whole file (hash-tracked)
    create_only: bool = False      # written once, then never touched
    must_mention: list[str] = field(default_factory=list)


KERNEL = Path(__file__).resolve().parent.parent / "assets" / "kernel"


def kernel(name: str) -> str:
    return (KERNEL / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def fill(text: str, **values: str) -> str:
    for k, v in values.items():
        text = text.replace("{{" + k + "}}", v)
    return text


def q(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def frontmatter(pairs: list[tuple[str, str]]) -> str:
    return "---\n" + "".join(f"{k}: {v}\n" if v != "" else f"{k}:\n" for k, v in pairs) + "---\n"


def block(name: str, content: str) -> str:
    return f"<!-- studio:begin {name} -->\n{content.rstrip()}\n<!-- studio:end {name} -->"


def table(head: list[str], rows: list[list[str]]) -> str:
    if not rows:
        return "_None._"
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join(c.replace("|", "\\|") or "-" for c in row) + " |" for row in rows]
    return "\n".join(lines)


def code(names) -> str:
    return ", ".join(f"`{n}`" for n in names) or "-"


def owned_by(spec: Spec, agent: str) -> dict[str, list[str]]:
    return {
        "areas": [p for a in spec.rows("area") if a.get("owner") == agent for p in spec.expand(a["path"])],
        "artefacts": [a["id"] for a in spec.rows("artefact") if a.get("owner") == agent],
        "rules": [r["name"] for r in spec.rows("rule") if r.get("owner") == agent],
        "gates": [g["id"] for g in spec.rows("gate") if g.get("owner") == agent],
        "reports": [a["name"] for a in spec.rows("agent") if a.get("reports_to") == agent],
    }


def plan(spec: Spec) -> list[Item]:
    items: list[Item] = []
    agents, skills, phases = spec.rows("agent"), spec.rows("skill"), spec.rows("phase")
    hints = tomllib.loads(kernel("stubs/skill-hints.toml"))

    def stub(path, kind, name, lines, fm=None, mention=(), **values):
        """A Markdown file from a kernel stub, with one script-owned block `name`."""
        text = "\n".join(lines)
        body = fill(kernel(f"stubs/{kind}.md"), **{name: block(name, text)}, **values)
        items.append(Item(path, "reference" if kind == "doc" else kind, fm, {name: text}, body,
                          must_mention=list(mention)))

    def title(name):
        return name.replace("-", " ").capitalize()

    for a in agents:
        tier = spec.tiers.get(a.get("model_tier"), {})
        pairs = [("name", a["name"]), ("description", q(a.get("description", ""))),
                 ("tools", ", ".join(a.get("tools", []))), ("model", tier.get("model", "inherit"))]
        if tier.get("effort"):
            pairs.append(("effort", tier["effort"]))
        if a.get("max_turns"):
            pairs.append(("maxTurns", str(a["max_turns"])))
        own = owned_by(spec, a["name"])
        scope = [f"- Role: {a.get('title')} ({a.get('department')}, tier {a.get('tier')})",
                 f"- Reports to: {code([a['reports_to']]) if a.get('reports_to') else 'the user'}"]
        if a.get("decides"):
            scope.append(f"- Settles conflicts about: {a['decides']}")
        for label, key in (("Leads", "reports"), ("Owns", "areas"), ("Accountable for", "artefacts"),
                           ("Keeps the rules", "rules"), ("Runs the gates", "gates")):
            if own[key]:
                scope.append(f"- {label}: {code(own[key])}")
        if a.get("when"):
            scope.append(f"- Exists only when `{a['when']}` in `{spec.config}`; otherwise say you are the wrong role")
        stub(f".claude/agents/{a['name']}.md", "agent", "scope", scope, frontmatter(pairs),
             title=a.get("title", a["name"]), studio=spec.name, not_assessed=spec.not_assessed)

    for r in spec.rows("rule"):
        paths = [p for raw in r.get("paths", []) for p in spec.expand(raw)]
        fm = "---\npaths:\n" + "".join(f"  - {q(p)}\n" for p in dict.fromkeys(paths)) + "---\n"
        scope = [f"- Owner: `{r.get('owner')}`", f"- In one line: {r.get('summary', '')}"]
        if r.get("when"):
            scope.append(f"- Applies only when `{r['when']}` in `{spec.config}`; otherwise ignore this file")
        stub(f".claude/rules/{r['name']}.md", "rule", "scope", scope, fm, title=title(r["name"]))

    for s in skills:
        pairs = [("name", s["name"]), ("description", q(s.get("description", "")))]
        for key, fm_key, val in (("argument_hint", "argument-hint", q), ("allowed_tools", "allowed-tools", ", ".join),
                                 ("model", "model", str)):
            if s.get(key):
                pairs.append((fm_key, val(s[key])))
        if s.get("invocation", "user") == "user":
            pairs.append(("disable-model-invocation", "true"))
        contract = [f"- Kind: {s.get('kind')}" + (f", phase `{s['phase']}`" if s.get("phase") else ", any phase")]
        for label, key in (("Agents", "agents"), ("Gates", "gates"), ("Reads", "consumes"), ("Writes", "produces")):
            if s.get(key):
                contract.append(f"- {label}: {code(s[key])}")
        scripts = [f"{sc['name']}.{sc.get('language', 'sh')}" for sc in spec.rows("script")
                   if s["name"] in sc.get("used_by", [])]
        if s.get("packs"):
            contract.append("- Knowledge packs: " + code(f".claude/packs/{n}/" for n in s["packs"]))
        if scripts:
            contract.append("- Scripts: " + code(f".claude/scripts/{n}" for n in scripts))
        if s.get("reads"):
            contract.append(f"- Settings read from `{spec.config}`: {code(s['reads'])}")
        if s.get("verdicts"):
            contract.append(f"- Verdict, exactly one of: {' / '.join(s['verdicts'])}")
        mention = [*s.get("agents", []), *s.get("gates", []), *s.get("reads", []), *s.get("verdicts", []),
                   *s.get("packs", []), *scripts]
        stub(f".claude/skills/{s['name']}/SKILL.md", "skill", "contract", contract, frontmatter(pairs), mention,
             title=title(s["name"]), hint=hints.get(s.get("kind"), hints["utility"]),
             not_assessed=spec.not_assessed)

    for g in spec.rows("gate"):
        used = [s["name"] for s in skills if g["id"] in s.get("gates", [])]
        contract = [f"- Decides: {g.get('decides')}", f"- Owner: `{g.get('owner')}`",
                    f"- Run by: {code(used)}", f"- Verdict, exactly one of: {' / '.join(g.get('verdicts', []))}"]
        stub(f".claude/docs/gates/{g['id']}.md", "gate", "contract", contract, None, g.get("verdicts", []),
             title=g["id"], not_assessed=spec.not_assessed)

    for a in spec.rows("artefact"):
        if a.get("sections"):
            body = f"# {a.get('name', a['id'])}\n\n" + "".join(
                f"## {sec}\n\n<!-- STUB: what this section must contain, and how a reviewer tells it is complete -->\n\n"
                for sec in a["sections"])
            items.append(Item(f".claude/docs/templates/{a['id']}.md", "template", None, {}, body))

    for p in spec.rows("pack"):
        stub(f".claude/packs/{p.get('set')}/{p['name']}.md", "pack", "scope",
             [f"- Set: `{p.get('set')}`", f"- In one line: {p.get('summary', '')}",
              f"- Owner: `{p.get('owner')}`", f"- Basis: {p.get('basis', '')}"], title=title(p["name"]))
    for d in spec.rows("doc"):
        stub(f".claude/docs/{d['name']}.md", "doc", "scope",
             [f"- Topic: {d.get('topic', '')}", f"- Owner: `{d.get('owner')}`", f"- Basis: {d.get('basis', '')}"],
             title=title(d["name"]))
    for sc in spec.rows("script"):
        ext = sc.get("language", "sh")
        values = dict(name=sc["name"], purpose=sc.get("purpose", ""), ext=ext)
        for path, src in ((f"{sc['name']}.{ext}", f"script.{ext}"), (f"tests/test_{sc['name']}.{ext}", f"script-test.{ext}")):
            items.append(Item(f".claude/scripts/{path}", "script", raw=True, create_only=True,
                              content=fill(kernel(f"stubs/{src}"), **values)))

    # --- generated docs
    def doc(name, heading, content, intro="Change the spec and run `scaffold`; text outside the block is yours."):
        text = f"# {heading}\n\n{intro} Generated from `{SPEC_PATH}`.\n\n{block(name, content)}\n"
        items.append(Item(f".claude/docs/{name}.md", "doc", None, {name: content}, text))

    roster = []
    for tier in sorted({a.get("tier", 0) for a in agents}):
        rows = [[f"`{a['name']}`", a.get("title", ""), a.get("department", ""),
                 f"`{a['reports_to']}`" if a.get("reports_to") else "the user",
                 code(owned_by(spec, a["name"])["areas"]), f"`{a['when']}`" if a.get("when") else "always",
                 a.get("basis", "")] for a in agents if a.get("tier") == tier]
        roster.append(f"## Tier {tier}\n\n" + table(
            ["Role", "Job title", "Department", "Reports to", "Owns", "Exists when", "Basis"], rows))
    if spec.rows("omitted"):
        roster.append("## Left out\n\nFunctions the company has and this studio does not staff.\n\n" + table(
            ["Job title", "Why"], [[o.get("title", ""), o.get("reason", "")] for o in spec.rows("omitted")]))
    doc("roster", "Roster", "\n\n".join(roster))

    decides = "\n".join(f"- {a['decides'].capitalize()}: `{a['name']}`" for a in agents if a.get("decides"))
    items.append(Item(".claude/docs/coordination.md", "doc", None, {"decides": decides},
                      fill(kernel("docs/coordination.md"), decides=block("decides", decides))))

    doc("rules-by-path", "Rules by path", table(
        ["Paths", "Rule", "Owner", "Applies when"],
        [[code(p for raw in r.get("paths", []) for p in spec.expand(raw)), f"`.claude/rules/{r['name']}.md`",
          f"`{r.get('owner')}`", f"`{r['when']}`" if r.get("when") else "always"] for r in spec.rows("rule")]),
        "Before changing a file, read the rule whose paths match it. Claude Code loads the matching rule "
        "by itself; any other agent reads it from this table.")

    def skill_rows(sel):
        return [[f"`{s['name']}`", s.get("kind", ""), code(s.get("agents", [])), code(s.get("gates", [])),
                 code(s.get("consumes", [])), code(s.get("produces", []))] for s in sel]
    head = ["Workflow", "Kind", "Agents", "Gates", "Reads", "Writes"]
    parts = [f"## {p.get('name', p['id'])}\n\n" + table(head, skill_rows([s for s in skills if s.get("phase") == p["id"]]))
             + (f"\n\nExit gate: `{p['exit_gate']}`" if p.get("exit_gate") else "") for p in phases]
    parts.append("## Any phase\n\n" + table(head, skill_rows([s for s in skills if not s.get("phase")])))
    doc("workflows", "Workflows", "\n\n".join(parts),
        "Each workflow is a skill: `.claude/skills/<name>/SKILL.md`.")

    readers = lambda key: code(s["name"] for s in skills if key in s.get("reads", []))  # noqa: E731
    config = "## Settings\n\n" + table(
        ["Key", "Values", "Default", "Set by", "Read by", "Effect"],
        [[f"`{k['key']}`", ", ".join(k.get("values", [])), str(k.get("default", "")), f"`{k.get('writer')}`",
          readers(k["key"]), k.get("effect", "")] for k in spec.rows("knob")])
    if spec.axis:
        config += f"\n\n## Variants: `{spec.axis}`\n\nRead by: {readers(spec.axis)}\n\n" + table(
            [spec.axis, *spec.columns], [[r.get("name", ""), *[f"`{r.get(c, '')}`" for c in spec.columns]]
                                         for r in spec.variant_rows])
    doc("config", "Project settings", config,
        f"`{spec.config}` at the repository root holds these keys.")

    doc("escalation", "Model escalation", table(
        ["Step", "Model", "Effort"],
        [[f"`{t}`", spec.tiers[t].get("model", ""), spec.tiers[t].get("effort", "-")]
         for t in spec.ladder if t in spec.tiers]),
        "An agent that cannot finish may be started again one step up, on a stated reason. At the top step, "
        "stop and ask the user. Each role's own step is in its frontmatter.")

    doc("artefacts", "Artefacts", table(
        ["Artefact", "Lives in", "Phase", "Owner", "Template", "Written by", "Reviewed by"],
        [[a.get("name", a["id"]), f"`{a.get('path')}`", a.get("phase", ""), f"`{a.get('owner')}`",
          f"`.claude/docs/templates/{a['id']}.md`" if a.get("sections") else "-",
          code(s["name"] for s in skills if a["id"] in s.get("produces", [])),
          code(s["name"] for s in skills if a["id"] in s.get("consumes", []) and s.get("kind") in VERDICT_KINDS)]
         for a in spec.rows("artefact")]))

    sets = sorted({p.get("set", "") for p in spec.rows("pack")})
    library = "## Knowledge packs\n\n" + table(
        ["Set", "Folder", "Packs", "Read by"],
        [[f"`{n}`", f"`.claude/packs/{n}/`", code(p["name"] for p in spec.rows("pack") if p.get("set") == n),
          code(s["name"] for s in skills if n in s.get("packs", []))] for n in sets])
    library += "\n\n## Reference documents\n\n" + table(
        ["Document", "Topic", "Owner", "Basis"],
        [[f"`.claude/docs/{d['name']}.md`", d.get("topic", ""), f"`{d.get('owner')}`", d.get("basis", "")]
         for d in spec.rows("doc")])
    library += "\n\n## Scripts\n\n" + table(
        ["Script", "Reports", "Run by"],
        [[f"`.claude/scripts/{sc['name']}.{sc.get('language', 'sh')}`", sc.get("purpose", ""),
          code(sc.get("used_by", []))] for sc in spec.rows("script")])
    doc("library", "Library", library,
        "The studio's domain knowledge and helper scripts. Read a pack or document when a workflow names it.")

    for name in KERNEL_DOCS:
        items.append(Item(f".claude/docs/{name}", "kernel-doc", raw=True,
                          content=fill(kernel(f"docs/{name}"), checkpoint=spec.checkpoint, config=spec.config,
                                       not_assessed=spec.not_assessed)))

    # --- index
    layout = table(["Path", "Holds", "Owner"], [[code(spec.expand(a["path"])), a.get("holds", ""),
                                                 f"`{a.get('owner')}`"] for a in spec.rows("area")])
    flows = "\n".join(
        f"- **{p.get('name', p['id'])}**: {code(s['name'] for s in skills if s.get('phase') == p['id'])}" for p in phases)
    flows += f"\n- **Any phase**: {code(s['name'] for s in skills if not s.get('phase'))}"
    collab = kernel(f"collaboration-{spec.collaboration}.md").strip() if spec.collaboration in COLLABORATION else ""
    blocks = {"collaboration": collab, "layout": layout, "decides": decides, "workflows": flows}
    items.append(Item("AGENTS.md", "index", None, blocks, fill(
        kernel("AGENTS.md"), name=spec.name, domain=spec.domain, checkpoint=spec.checkpoint, config=spec.config,
        **{k: block(k, v) for k, v in blocks.items()})))
    items.append(Item("CLAUDE.md", "index", raw=True, create_only=True, content=kernel("CLAUDE.md")))

    # --- config, hooks, settings
    lines = [f"# {spec.name}: project settings. Keys and their effects: .claude/docs/config.md", ""]
    if phases:
        lines.append(f"stage = {q(phases[0]['id'])}")
    if spec.axis and spec.variant_rows:
        lines.append(f"{spec.axis} = {q(spec.variant_rows[0].get('name', ''))}")
    lines += [f"{k['key']} = {q(str(k.get('default', '')))}" for k in spec.rows("knob")]
    items.append(Item(spec.config, "config", raw=True, create_only=True, content="\n".join(lines) + "\n"))

    hooks: dict[str, list[dict]] = {}

    def register(event, matcher, script):
        entry = {"hooks": [{"type": "command", "command": f'bash "$CLAUDE_PROJECT_DIR/.claude/hooks/{script}"'}]}
        if matcher:
            entry = {"matcher": matcher, **entry}
        hooks.setdefault(event, []).append(entry)

    for script, event, matcher in KERNEL_HOOKS:
        register(event, matcher, script)
    for script in dict.fromkeys(s for s, _, _ in KERNEL_HOOKS):
        items.append(Item(f".claude/hooks/{script}", "hook", raw=True,
                          content=fill(kernel(f"hooks/{script}"), checkpoint=spec.checkpoint, config=spec.config)))
    for h in spec.rows("hook"):
        register(h.get("event", ""), h.get("matcher", ""), f"{h['name']}.sh")
        items.append(Item(f".claude/hooks/{h['name']}.sh", "hook", raw=True, create_only=True, content=fill(
            kernel("stubs/hook.sh"), name=h["name"], event=h.get("event", ""), matcher=h.get("matcher", "") or "every call",
            purpose=h.get("purpose", ""))))
    settings = {**json.loads(kernel("settings.json")), "hooks": hooks}
    items.append(Item(".claude/settings.json", "settings", raw=True, content=json.dumps(settings, indent=2) + "\n"))
    items.append(Item(".claude/studio/protected.tsv", "settings", raw=True, content="".join(
        f"{path}\t{p.get('message', '')}\n" for p in spec.rows("protect") for raw in p.get("paths", [])
        for path in spec.expand(raw))))
    session = str(Path(spec.checkpoint).parent).replace("\\", "/")
    items.append(Item(f"{session}/.gitignore", "settings", raw=True, content="*\n!.gitignore\n"))
    return items


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


def write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def split_frontmatter(text: str) -> tuple[str | None, str]:
    if text.startswith("---\n"):
        end = text.find("\n---\n", 3)
        if end != -1:
            return text[:end + 5], text[end + 5:]
    return None, text


def reconcile(item: Item, text: str) -> tuple[str, list[str]]:
    """The file as the spec wants it, and what could not be brought in line."""
    problems = []
    fm, body = split_frontmatter(text)
    if item.frontmatter is not None:
        if fm is None:
            problems.append("has no frontmatter")
        else:
            fm = item.frontmatter
    found = {m.group(1) for m in BLOCK_RE.finditer(body)}
    problems += [f"has no `studio:begin {name}` block" for name in item.blocks if name not in found]
    body = BLOCK_RE.sub(lambda m: block(m[1], item.blocks[m[1]]) if m[1] in item.blocks else m[0], body)
    return (fm or "") + body, problems


def has_stub(path: Path, text: str) -> bool:
    return (STUB_MD if path.suffix == ".md" else STUB_SH) in text


def cmd_init(root: Path, args) -> int:
    if (root / SPEC_PATH).exists():
        print(f"{SPEC_PATH} exists: left as it is")
    else:
        write(root / SPEC_PATH, kernel("studio.toml"))
        print(f"wrote {SPEC_PATH}")
    return 0


def cmd_validate(root: Path, args) -> int:
    return validate(load(root)).emit()


def valid_spec(root: Path, what: str) -> tuple[Spec | None, Report]:
    spec = load(root)
    r = validate(spec)
    if any(f.level == "ERROR" for f in r.findings):
        r.emit()
        print(f"the spec does not validate; {what} NOT CHECKED.")
        return None, r
    return spec, r


def cmd_coverage(root: Path, args) -> int:
    spec, _ = valid_spec(root, "coverage")
    if spec is None:
        return 1
    found = coverage(spec)
    for f in found:
        print(f)
    print(f"{len(found)} observation(s). These are things to look at, not verdicts.")
    return 0


def cmd_plan(root: Path, args) -> int:
    spec = load(root)
    counts: dict[str, int] = {}
    for item in plan(spec):
        counts[item.kind] = counts.get(item.kind, 0) + 1
        if args.files:
            print(f"{item.kind:11} {item.path}")
    stubs = sum(counts.get(k, 0) for k in (*BODY_KINDS, "script")) + len(spec.rows("hook"))
    for kind, n in counts.items():
        print(f"{kind:11} {n}")
    print(f"{stubs} file(s) need a body written by an author.")
    return 0


def cmd_scaffold(root: Path, args) -> int:
    spec = load(root)
    report = validate(spec)
    if report.emit():
        print("the spec does not validate; nothing written.")
        return 1
    mpath = root / MANIFEST_PATH
    manifest = json.loads(read(mpath)) if mpath.exists() else {}
    created = updated = 0
    notes = []
    for item in plan(spec):
        path = root / item.path
        if not path.exists():
            text = item.content if item.raw else (item.frontmatter or "") + item.body
            write(path, text)
            if item.raw and not item.create_only:
                manifest[item.path] = digest(text)
            created += 1
            continue
        current = read(path)
        if item.create_only:
            if item.path == "CLAUDE.md" and not INDEX_IMPORT.search(current):
                notes.append("left CLAUDE.md: it does not import AGENTS.md; add a line `@AGENTS.md`, "
                             "or Claude Code will not load the studio's index")
            continue
        if item.raw:
            if current == item.content:
                manifest[item.path] = digest(current)
            elif digest(current) == manifest.get(item.path) or args.force:
                write(path, item.content)
                manifest[item.path] = digest(item.content)
                updated += 1
            else:
                notes.append(f"left {item.path}: changed by hand since it was generated "
                             "(merge by hand, or run with --force to replace it)")
            continue
        wanted, problems = reconcile(item, current)
        notes += [f"left part of {item.path}: it {p}" for p in problems]
        if wanted != current:
            write(path, wanted)
            updated += 1
    write(mpath, json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    for n in notes:
        print(n)
    print(f"created {created}, updated {updated}, left {len(notes)}")
    return 0


def cmd_status(root: Path, args) -> int:
    rows: dict[str, list[tuple[str, bool]]] = {}
    for item in plan(load(root)):
        if item.kind in BODY_KINDS or (item.kind in ("hook", "script") and item.create_only):
            path = root / item.path
            rows.setdefault(item.kind, []).append((item.path, path.exists() and not has_stub(path, read(path))))
    for kind, done in rows.items():
        print(f"{kind:9} {sum(d for _, d in done)}/{len(done)} written")
        print("".join(f"          stub: {p}\n" for p, d in done if args.files and not d), end="")
    return 0


def imports(path: Path, depth: int = 0, seen: set | None = None) -> list[Path]:
    seen = seen if seen is not None else set()
    if path in seen or depth > 4:
        return []
    seen.add(path)
    out = [path]
    if not path.exists():
        return out
    for m in re.finditer(r"^@(\S+)\s*$", read(path), re.M):
        out += imports((path.parent / m.group(1)).resolve(), depth + 1, seen)
    return out


def cmd_lint(root: Path, args) -> int:
    spec, r = valid_spec(root, "the files are")
    if spec is None:
        return 1
    items = plan(spec)
    for item in items:
        path = root / item.path
        if not path.exists():
            r.err("missing", item.path, "planned by the spec and not on disk: run `scaffold`")
            continue
        text = read(path)
        if item.raw:
            if item.kind in ("hook", "script") and item.create_only and has_stub(path, text) \
                    and not args.allow_stubs:
                r.err("stub", item.path, "still a stub")
            continue
        wanted, problems = reconcile(item, text)
        for p in problems:
            r.err("drift", item.path, f"{p}: restore it, then run `scaffold`")
        if not problems and wanted != text:
            r.err("drift", item.path, "frontmatter or a studio block differs from the spec: run `scaffold`")
        if has_stub(path, text):
            if not args.allow_stubs:
                r.err("stub", item.path, f"{text.count(STUB_MD)} stub(s) left")
            continue
        prose = BLOCK_RE.sub("", split_frontmatter(text)[1])
        for word in item.must_mention:
            if word not in prose:
                r.err("mention", item.path, f"the spec gives it `{word}`, and the text outside the studio "
                      "block never says when or how it is used")
    r.counts.update({f"{k}s": sum(i.kind == k and (root / i.path).exists() for i in items) for k in ("agent", "rule", "skill")})

    for folder, pattern, kind in ((".claude/agents", "*.md", "agent"), (".claude/rules", "**/*.md", "rule"),
                                  (".claude/skills", "*/SKILL.md", "skill")):
        known = {i.path for i in items if i.kind == kind}
        base = root / folder
        for p in sorted(base.glob(pattern)) if base.is_dir() else []:
            rel = p.relative_to(root).as_posix()
            if rel not in known:
                r.add("WARN", "orphan", rel, "on disk and not in the spec: add it to the spec or remove it")

    settings = root / ".claude/settings.json"
    hooks_seen = 0
    if settings.exists():
        try:
            data = json.loads(read(settings))
        except json.JSONDecodeError as e:
            r.err("settings", ".claude/settings.json", f"not valid JSON: {e}")
            data = {}
        registered = json.dumps(data.get("hooks", {}))
        for script in sorted(set(re.findall(r"\.claude/hooks/[\w.-]+", registered))):
            hooks_seen += 1
            if not (root / script).exists():
                r.err("missing", script, "registered in settings.json and not on disk")
        for item in items:
            if item.kind == "hook" and item.path not in registered:
                r.err("hook-unregistered", item.path, "not registered in .claude/settings.json: it never runs")
    r.counts["hooks"] = hooks_seen

    claude, agents_md = root / "CLAUDE.md", root / "AGENTS.md"
    if claude.exists() and not INDEX_IMPORT.search(read(claude)):
        r.err("index-import", "CLAUDE.md", "does not import AGENTS.md (a line `@AGENTS.md`): "
              "Claude Code reads CLAUDE.md and would never load the studio's index")
    loaded = imports(claude) if claude.exists() else []
    loaded += [] if agents_md.resolve() in loaded else [agents_md.resolve()]
    for p in loaded:
        if not p.exists():
            r.err("index-import", "CLAUDE.md", f"imports {p.name}, which does not exist")
    texts = [read(p) for p in loaded if p.exists()]
    texts += [x for p in sorted((root / ".claude/rules").glob("**/*.md"))
              if "paths:" not in (split_frontmatter(x := read(p))[0] or "")]
    size = sum(len(x.encode("utf-8")) for x in texts)
    level = "ERROR" if size > spec.index_budget else "NOTE"
    r.add(level, "index-budget", "always loaded", f"{size} bytes of {spec.index_budget} "
          "(AGENTS.md, CLAUDE.md, its imports, rules without paths)")
    listing = sum(len(a.get("description", "")) for a in spec.rows("agent")) + sum(
        len(s.get("description", "")) for s in spec.rows("skill") if s.get("invocation", "user") == "model")
    level = "WARN" if listing > spec.listing_budget else "NOTE"
    r.add(level, "listing-budget", "descriptions", f"{listing} bytes of {spec.listing_budget} "
          "(every agent, every model-invoked skill: loaded in every session)")
    unsourced = [f for f in coverage(spec) if f.code in ("role-unsourced", "content-unsourced", "assumption-unsourced")]
    if unsourced:
        r.add("NOTE", "unsourced", SPEC_PATH, f"{len(unsourced)} role(s), content item(s) or assumption(s) rest on model "
              "knowledge only: `coverage` lists them")
    return r.emit()


COMMANDS = {
    "init": (cmd_init, "create .studio/studio.toml from the skeleton"),
    "validate": (cmd_validate, "check the spec against itself"),
    "coverage": (cmd_coverage, "list what the spec leaves unowned, unreviewed or unsourced"),
    "plan": (cmd_plan, "count the files the spec will produce"),
    "scaffold": (cmd_scaffold, "write or update the files; never touches text an author wrote"),
    "status": (cmd_status, "how many planned files still have a stub body"),
    "lint": (cmd_lint, "check the files on disk against the spec"),
}


FLAGS = {"scaffold": [("--force", "replace generated files that were changed by hand")],
         "plan": [("--files", "list the files")], "status": [("--files", "list the stubs")],
         "lint": [("--allow-stubs", "skip files that still have a stub body")]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name, (_fn, text) in COMMANDS.items():
        p = sub.add_parser(name, help=text)
        p.add_argument("--root", default=".", help="project root (default: current folder)")
        for flag, flag_help in FLAGS.get(name, ()):
            p.add_argument(flag, action="store_true", help=flag_help)
    args = parser.parse_args(argv)
    try:
        return COMMANDS[args.command][0](Path(args.root).resolve(), args)
    except SpecError as e:
        print(f"ERROR {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
