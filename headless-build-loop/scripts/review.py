"""What critics get to see, what they have answered for, and what follows from it.

The loop proves that every changed line was delivered to a critic and answered. Whether the
critic thought about it cannot be proven.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

import gitwork as gw
from policy import glob_match

SEVERITIES = ("high", "medium", "low")
LEVELS = ("light", "normal", "heavy")
OPEN, RESOLVED, WITHDRAWN = "open", "resolved", "withdrawn"
MARK = re.compile(r"^\W*Review-Level\W*:\W*(light|normal|heavy)\b", re.I | re.M)
PATH_IN_TEXT = re.compile(r"[\w.@-]+(?:/[\w.@*-]+)+|[\w-]+\.[A-Za-z]\w{0,7}\b")
HUNK = re.compile(r"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)")


# --------------------------------------------------------------------------- the diff

@dataclass
class FileDiff:
    path: str
    old: str | None        # the name before a rename
    header: str
    hunks: list[str]
    added: int
    removed: int
    binary: bool

    @property
    def text(self) -> str:
        return self.header + "".join(self.hunks)

    @property
    def digest(self) -> str:
        """Equal when the item's own change is equal, wherever the lines moved to."""
        head = [x for x in self.header.split("\n") if not x.startswith("index ") or self.binary]
        body = [HUNK.sub("@@", h.split("\n", 1)[0]) + "\n" + h.split("\n", 1)[1] for h in self.hunks]
        return _hash("\n".join(head) + "".join(body))


def diff(wt: Path, old: str, new: str) -> list[FileDiff]:
    """Every changed file with its complete diff; attributes in the repository cannot hide one."""
    if old == new:
        return []
    empty = gw.git(wt, "hash-object", "-t", "tree", "--stdin", stdin="").strip()
    args = [f"--attr-source={empty}", "diff", "--no-ext-diff", "--no-textconv", "--no-color", "-M",
            "--submodule=short", "--src-prefix=a/", "--dst-prefix=b/", "-U3"]
    raw = gw.git(wt, *args, "--raw", "-z", old, new).split("\0")
    entries, i = [], 0
    while i < len(raw) and raw[i]:
        kind = raw[i].split(" ")[4][0]
        moved = kind in "RC"
        entries.append((kind, raw[i + 1] if moved else None, raw[i + 2 if moved else i + 1]))
        i += 3 if moved else 2
    patches = re.split(r"(?m)^(?=diff --git )", gw.git(wt, *args, "-p", old, new))[1:]
    out = []
    for kind, before, path in entries:
        n = 2 if kind == "T" else 1  # a file that became a link is a deletion and a creation
        out.append(_file(path, before, "".join(patches[:n])))
        patches = patches[n:]
    if patches:
        raise gw.GitError("the diff does not match its list of files")
    return out


def _file(path: str, old: str | None, patch: str) -> FileDiff:
    parts = re.split(r"(?m)^(?=@@ -)", patch)
    hunks = parts[1:]
    lines = [x for h in hunks for x in h.split("\n")[1:]]
    return FileDiff(path, old, parts[0], hunks, sum(x.startswith("+") for x in lines),
                    sum(x.startswith("-") for x in lines), "\nBinary files " in parts[0])


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()[:24]


# --------------------------------------------------------------------------- parts

def split_file(f: FileDiff, limit: int) -> list[str]:
    """The file's diff in pieces of at most `limit` characters, each with its headers."""
    out, cur = [], ""
    for hunk in f.hunks or [""]:
        if len(cur) + len(hunk) <= limit and cur:
            cur += hunk
        elif len(f.header) + len(hunk) <= limit:
            out += [cur] if cur else []
            cur = f.header + hunk
        else:
            out += [cur] if cur else []
            cur = ""
            out += _split_hunk(f.header, hunk, limit)
    return out + ([cur] if cur else [])


def _split_hunk(header: str, hunk: str, limit: int) -> list[str]:
    first, _, body = hunk.partition("\n")
    m = HUNK.match(first)
    old, new = int(m.group(1)), int(m.group(2))
    room = max(200, limit - len(header) - 80)
    out, cur, start = [], "", (old, new)

    def close():
        if cur:
            out.append(f"{header}@@ -{start[0]} +{start[1]} @@ (part of a longer hunk)\n{cur}")

    for line in body.split("\n")[:-1] if body.endswith("\n") else body.split("\n"):
        pieces = [line[k:k + room] for k in range(0, len(line), room)] or [""]
        for k, piece in enumerate(pieces):
            text = (piece if k == 0 else f"{line[:1]}(the same line goes on) {piece}") + "\n"
            if cur and len(cur) + len(text) > room:
                close()
                cur, start = "", (old, new)
            cur += text
        old += line[:1] in (" ", "-", "")
        new += line[:1] in (" ", "+", "")
    close()
    return out


def split_doc(path: str, text: str, limit: int) -> list[str]:
    out, cur, first, n = [], "", 1, 0
    room = max(200, limit - len(path) - 60)
    for n, line in enumerate(text.splitlines(), 1):
        for k in range(0, max(1, len(line)), room):
            piece = line[k:k + room] + "\n"
            if cur and len(cur) + len(piece) > room:
                out.append(f"### {path} (from line {first})\n{cur}")
                cur, first = "", n
            cur += piece
    return out + ([f"### {path} (from line {first})\n{cur}"] if cur else [])


def pack(pieces: list[str], limit: int) -> list[str]:
    out = []
    for p in pieces:
        if out and len(out[-1]) + len(p) + 1 <= limit:
            out[-1] += "\n" + p
        else:
            out.append(p)
    return out


# --------------------------------------------------------------------------- the packet

@dataclass
class Packet:
    files: str             # the list that every call holds
    parts: list[str]
    digests: dict[str, str]
    not_reviewed: list[str]


def code_packet(wt: Path, base: str, head: str, record: dict, docs: dict[str, str], limit: int,
                exclude: list[str], denied: list[str], from_finalize: set[str] = frozenset()) -> Packet:
    """What this critic has not answered for yet, between base and head."""
    now = diff(wt, base, head)
    seen, last = record.get("covered") or {}, record.get("head")
    if last and not gw.is_ancestor(wt, last, head):
        seen, last = {}, None      # rebased: everything is new
    since = {f.path: f for f in diff(wt, last, head)} if last and record.get("base") == base else {}
    rows, texts, digests, skipped = [], [], {}, []
    for f in now:
        name = f.path + (f" (was {f.old})" if f.old else "")
        row = f"- {name}: +{f.added} -{f.removed}"
        digests[f.path] = f.digest
        if f.path in from_finalize and f.path not in seen:
            rows.append(row + " (written by the framework's final command)")
            continue
        why = "protected" if glob_match(f.path, denied) or (f.old and glob_match(f.old, denied)) else \
            "binary" if f.binary else "excluded by the project" if glob_match(f.path, exclude) else None
        if why:
            skipped.append(f"{f.path} ({why})")
            rows.append(f"{row} - NOT REVIEWED: {why}")
        elif seen.get(f.path) == f.digest:
            rows.append(row + " (you reviewed this before)" if seen else row)
        else:
            rows.append(row)
            shown = since.get(f.path) if f.path in seen else f
            texts += split_file(shown or f, limit)
    for path in sorted(set(seen) - set(digests)):
        rows.append(f"- {path}: no longer changed")
        if path in since and not glob_match(path, denied + list(exclude)) and not since[path].binary:
            texts += split_file(since[path], limit)
    doc_pieces = [] if last or seen else [p for path, text in docs.items() for p in split_doc(path, text, limit)]
    return Packet("\n".join(rows) or "(no files)", _with_docs(doc_pieces, texts, limit), digests, skipped)


def plan_packet(docs: dict[str, str], record: dict, limit: int) -> Packet:
    seen = record.get("covered") or {}
    digests = {path: _hash(text) for path, text in docs.items()}
    rows = [f"- {p}: {len(t.splitlines())} lines" + (" (you reviewed this before)" if seen.get(p) == digests[p] else "")
            for p, t in docs.items()]
    pieces = [x for p, t in docs.items() if seen.get(p) != digests[p] for x in split_doc(p, t, limit)]
    return Packet("\n".join(rows), pack(pieces, limit), digests, [])


def _with_docs(docs: list[str], texts: list[str], limit: int) -> list[str]:
    """Each call is a new session, so a plan that is short enough goes along with every part."""
    plan = "\n".join(docs)
    if plan and texts and len(plan) <= limit // 3:
        return [f"{plan}\n{p}" for p in pack(texts, limit - len(plan) - 1)]
    return pack(docs, limit) + pack(texts, limit)


# --------------------------------------------------------------------------- answers

def parse_answer(text: str) -> tuple[dict | None, str | None]:
    """The critic's JSON, or why there is no usable answer."""
    dec, found = json.JSONDecoder(), None
    for m in reversed(list(re.finditer(r"\{", text))):
        try:
            data, _ = dec.raw_decode(text[m.start():])
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and "verdict" in data:
            found = data
            break
    if found is None:
        return None, "no JSON with a verdict in the answer"
    verdict = str(found["verdict"]).lower()
    if verdict not in ("pass", "fail"):
        return None, f"unknown verdict {verdict!r}"
    out = {"verdict": verdict, "findings": [], "earlier": {}, "score": None, "raise_to": None}
    for f in found.get("findings") or []:
        if isinstance(f, dict):
            sev = str(f.get("severity", "")).lower()
            out["findings"].append({"severity": sev if sev in SEVERITIES else "high", **{
                k: str(f.get(k) or "") for k in ("title", "where", "evidence", "fix")}})
    for e in found.get("earlier") or []:
        if isinstance(e, dict) and str(e.get("status", "")).lower() in (OPEN, RESOLVED, WITHDRAWN):
            out["earlier"][str(e.get("id"))] = str(e["status"]).lower()
    if isinstance(found.get("score"), (int, float)) and not isinstance(found["score"], bool):
        out["score"] = float(found["score"])
    level = str(found.get("raise_to") or "").lower()
    out["raise_to"] = level if level in LEVELS else None
    if verdict == "fail" and not out["findings"] and OPEN not in out["earlier"].values():
        return None, "the verdict is fail, but no finding says why"
    return out, None


def merge(record: dict, name: str, answers: list[dict], blocking: list[str]) -> None:
    """Work the answers to all parts of one review into the critic's record."""
    findings = record.setdefault("findings", {})
    for fid, f in findings.items():
        if f["status"] == OPEN:
            said = {a["earlier"][fid] for a in answers if fid in a["earlier"]}
            closed = said - {OPEN}
            if closed and OPEN not in said:
                f["status"] = RESOLVED if RESOLVED in closed else WITHDRAWN
    known = {(f["title"].lower(), f["where"]) for f in findings.values() if f["status"] == OPEN}
    for f in (f for a in answers for f in a["findings"]):
        if (f["title"].lower(), f["where"]) not in known:
            findings[f"{name}-{len(findings) + 1}"] = {
                **f, "title": f["title"] or "untitled finding", "status": OPEN, "blocking": f["severity"] in blocking}
            known.add((f["title"].lower(), f["where"]))
    scores = [a["score"] for a in answers if a["score"] is not None]
    record["score"] = min(scores) if scores else None


def open_findings(record: dict, only_blocking: bool = False) -> dict[str, dict]:
    return {i: f for i, f in (record.get("findings") or {}).items()
            if f["status"] == OPEN and (f["blocking"] or not only_blocking)}


# --------------------------------------------------------------------------- levels

def highest(*levels: str | None) -> str:
    return max((x for x in levels if x), key=LEVELS.index, default="normal")


def level_by_rule(rules: list[dict], paths: list[str], added: int | None) -> tuple[str, str]:
    """(level, the rule behind it). `added` is None for a plan, where no diff exists yet.

    A rule matches when all its conditions do. Above normal one path is enough; for light every
    path has to match, or a change of code and documents would count as a change of documents.
    """
    hits = []
    for r in rules or []:
        checks = []
        if r.get("paths"):
            hit = [p for p in paths if glob_match(p, r["paths"])]
            checks.append(bool(hit) if r["level"] != "light" else bool(paths) and len(hit) == len(paths))
        for key, value in (("lines", added), ("files", len(paths) if added is not None else None)):
            if f"min_{key}" in r:
                checks.append(value is not None and value >= r[f"min_{key}"])
            if f"max_{key}" in r:
                checks.append(value is not None and value <= r[f"max_{key}"])
        if checks and all(checks):
            hits.append((r["level"], json.dumps({k: v for k, v in r.items() if k != "level"})))
    return max(hits, key=lambda h: LEVELS.index(h[0]), default=("normal", "no rule matched"))


def plan_level(rules: list[dict], docs: dict[str, str]) -> tuple[str, str]:
    paths = sorted({p for t in docs.values() for p in PATH_IN_TEXT.findall(t)})
    level, rule = level_by_rule([r for r in rules or [] if r["level"] != "light"], paths, None)
    marks = [m.lower() for t in docs.values() for m in MARK.findall(t)]
    marked = highest(*marks) if marks else None
    if marked and LEVELS.index(marked) > LEVELS.index(level):
        return marked, "Review-Level in the plan"
    return level, rule


def choose(critics: list[dict], spec: dict) -> list[dict] | None:
    """The critics for a level, in the order of the config; None when there are too few."""
    out, providers = [], set()
    for c in critics:
        if spec.get("distinct_providers") and c["provider"] in providers:
            continue
        out.append(c)
        providers.add(c["provider"])
        if len(out) == spec["critics"]:
            return out
    return None
