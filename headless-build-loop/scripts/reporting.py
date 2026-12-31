"""What the person can see: measurements, status.json, dashboard.html, REPORT.md and `why`."""
from __future__ import annotations

import json
import time
from collections import defaultdict
from pathlib import Path

import config as cf
import loopcore as lc

STATUS_SCHEMA = 1
TEMPLATE = Path(__file__).resolve().parent.parent / "templates" / "dashboard.html"
NEEDS = {"approval", "person_task", "parked", "question", "permission"}


def iso(t: float | None) -> str | None:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t)) if t else None


# --------------------------------------------------------------------------- measurements

def measure(engine, work, kind: str, name: str, res: dict, before: float, role: dict | None) -> None:
    from agents import usage
    use = usage(res) if role else {}
    row = {"at": lc.now(), "item": work.item.id, "step": work.st["step"], "kind": kind, "name": name,
           "provider": role["provider"] if role else None, "model": cf.model_of(role) if role else None,
           "worked_s": res["worked_s"], "suspended_s": res["suspended_s"], "free_gb_before": round(before, 2),
           "free_gb_after": round(engine.ws.free_gb(work.wt), 2), "code": res["code"], "timeout": res["timeout"], "agent": bool(role),
           "tokens_in": use.get("tokens_in"), "tokens_out": use.get("tokens_out"), "cost_usd": use.get("cost_usd")}
    with engine.lock, open(lc.state_dir(engine.project) / "metrics.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def rows(project: Path, name: str) -> list[dict]:
    path = lc.state_dir(project) / name
    out = []
    for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else []:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue  # a line that a crash cut off
    return out


def totals(measured: list[dict], by: str) -> dict[str, dict]:
    out: dict[str, dict] = defaultdict(lambda: {"calls": 0, "rounds": 0, "worked_s": 0.0, "suspended_s": 0.0, "tokens_in": 0,
                                                "tokens_out": 0, "cost_usd": 0.0, "unknown": 0, "disk_gb": 0.0})
    for r in measured:
        t = out[r[by]]
        t["calls"] += 1
        t["rounds"] += r["kind"] in ("build", "fix")
        t["disk_gb"] += r["free_gb_before"] - r["free_gb_after"]
        t["unknown"] += bool(r["agent"] and r["tokens_in"] is None)
        for k in ("worked_s", "suspended_s", "tokens_in", "tokens_out", "cost_usd"):
            t[k] += r[k] or 0
    return dict(out)


def metrics_text(project: Path) -> str:
    measured = rows(project, "metrics.jsonl")
    if not measured:
        return "nothing measured yet"
    lines = []
    for by in ("item", "kind"):
        lines += ["", f"{by:32} rounds calls  worked  asleep  tokens in  tokens out     cost  disk used"]
        for name, t in totals(measured, by).items():
            unknown = f"  (tokens of {t['unknown']} calls are unknown)" if t["unknown"] else ""
            lines.append(f"{name[:32]:32} {t['rounds']:6} {t['calls']:5} {t['worked_s'] / 60:6.0f}m {t['suspended_s'] / 60:6.0f}m "
                         f"{t['tokens_in']:10,} {t['tokens_out']:11,} ${t['cost_usd']:7.2f} {t['disk_gb']:7.1f} GB{unknown}")
    return "\n".join(lines[1:])


# --------------------------------------------------------------------------- status

def status(engine, running: bool) -> dict:
    state, now = engine.state, engine.clock()
    items = [(i, state["items"][i.id]) for i in engine.items]
    waiting = [{"item": i.id, "for": scope, "until": iso(state["waits"][scope]["until"]), "reason": state["waits"][scope]["reason"]}
               for i, st in items if st["status"] == "waiting" for scope in st["waits_on"] if scope in state["waits"]]
    measured = totals(rows(engine.project, "metrics.jsonl"), "item")

    def row(item_id: str, st: dict) -> dict:
        t = measured.get(item_id, {})
        return {"item": item_id, "title": st["item"]["title"], "step": st["step"], "rounds": st["total_rounds"],
                "worked_s": round(t.get("worked_s", 0)), "cost_usd": round(t.get("cost_usd", 0), 2)}

    done = [{**row(k, st), "branch": st["branch"], "base": engine.base_ref(), "merged": bool(st["merged"]),
             "commit": st["finalized"] or st["checked"]} for k, st in state["items"].items() if st["status"] == "done"]
    needs = [{"id": q["id"], "kind": q["kind"], "item": q["item"], "text": q["text"], "since": q["created"], "assumed": q["default"]}
             for q in engine.inbox.all() if q["status"] == "open" and q["kind"] in NEEDS]
    order = ["approval", "person_task", "parked", "question", "permission"]
    needs.sort(key=lambda q: order.index(q["kind"]))
    doing = engine.now_doing
    return {
        "schema": STATUS_SCHEMA, "written": iso(time.time()), "written_unix": round(time.time()),
        "state": "stopped" if not running else "waiting" if waiting and not doing else "running",
        "project": engine.project.name, "message": engine.message,
        "needs_person": needs,
        "now": {**doing, "since": iso(doing["since"])} if doing else None,
        "waiting": waiting,
        "next": [{**row(i.id, st), "blocked": st["blocked"], "parked": st["reason"] if st["status"] == "parked" else None}
                 for i, st in items if st["status"] != "done"],
        "done": done,
        "notes": [n for n in [engine.docker] if n] + [f"{r['path']} could not be removed yet: {r['error']}"
                                                      for r in state["removals"] if r.get("error")],
        "config": engine.config_hash, "clock": iso(now)}


def write_all(engine, data: dict) -> None:
    _write_status(engine, data)
    _view(engine, "REPORT.md", report_text(engine, data))


def beat(engine) -> None:
    """A sign of life while a long step runs: the same facts with a new time."""
    engine.told.update(written=iso(time.time()), written_unix=round(time.time()))
    _write_status(engine, engine.told)


def _view(engine, name: str, text: str) -> None:
    """On Windows a program that holds the file open blocks this. That stops no work: the next write brings it up to date."""
    try:
        lc.write_text_atomic(lc.state_dir(engine.project) / name, text)
    except PermissionError as exc:
        lc.journal(engine.project, "view_not_written", file=name, error=str(exc))


def _write_status(engine, data: dict) -> None:
    _view(engine, "status.json", json.dumps(data, indent=2, ensure_ascii=False))
    embedded = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").replace("\u2028", " ").replace("\u2029", " ")
    _view(engine, "dashboard.html", TEMPLATE.read_text(encoding="utf-8").replace("__STATUS__", embedded))


# --------------------------------------------------------------------------- reports

def report_text(engine, data: dict) -> str:
    out = ["# headless-build-loop report", "", f"{data['written']}, {data['state']}. {data['message']}".rstrip(), ""]
    if data["needs_person"]:
        out += ["## Needs you", ""]
        out += [f"- {q['id']} [{q['kind']}] {q['text']}" + (f" (assumed meanwhile: {q['assumed']})" if q["assumed"] else "")
                for q in data["needs_person"]]
        out += ["", "Answer a question with `autoloop.py answer <id> \"...\"`; it reaches the builder in the next round.", ""]
    if data["waiting"]:
        out += ["## Waiting", ""] + [f"- {w['item']}: {w['for']} until {w['until']} ({w['reason']})" for w in data["waiting"]] + [""]
    out += ["## Items", "", "| Item | Status | Step | Rounds | Branch | Note |", "|---|---|---|---|---|---|"]
    for item_id, st in engine.state["items"].items():
        note = (st["message"] or st["blocked"] or "").splitlines()
        merged = " (merged)" if st["merged"] else ""
        out.append(f"| {item_id} | {st['status']}{': ' + st['reason'] if st['reason'] else ''} | {st['step']} | {st['total_rounds']} | "
                   f"{(st['branch'] or '-') + merged} | {_cell(note[0] if note else '')} |")
    for item_id, st in engine.state["items"].items():
        lines = [f"- {n}" for n in st["notes"][-20:]] + [f"- not reviewed: {n}" for n in st["not_reviewed"]]
        lines += [f"- task {k} {v['status']} by the person at {(v.get('commit') or '')[:10]}: {v.get('note') or ''}"
                  for k, v in st["person"].items() if v["status"] == "closed"]
        wt = Path(st["worktree"]) if st["worktree"] else None
        if st["status"] == "done" and st["branch"]:
            lines.insert(0, f"- branch `{st['branch']}`, base `{engine.base_ref()}`, last commit `{(st['finalized'] or st['checked'] or '')[:10]}`")
        if st["status"] in ("parked", "done") and st["ready"] and wt and wt.exists():
            lines.append(f"- its worktree stays: {wt}" + _size(engine, st, wt))
        if lines:
            out += ["", f"### {item_id}", "", *lines]
    if data["notes"]:
        out += ["", "## Notes", ""] + [f"- {n}" for n in data["notes"]]
    return "\n".join(out) + "\n"


def _size(engine, st: dict, wt: Path) -> str:
    """Counting a large folder takes seconds, so it is done once per change of status."""
    key = f"{st['status']}-{st['seq']}"
    if (st.get("size") or [None])[0] != key:
        from gitwork import folder_size
        st["size"] = [key, folder_size(wt)]
    return f" ({st['size'][1] / 1024 ** 2:,.0f} MB)"


def _cell(text: str) -> str:
    return text.replace("|", "\\|")[:160]


def item_report(engine, work) -> Path:
    """A finished item in Markdown, for example as the text of a pull request."""
    st, item = work.st, work.item
    out = [f"# {item.title}", "", f"{item.id}, {st['total_rounds']} rounds.", "", "## Commits", ""]
    out += [f"- {c['sha'][:10]} {c['group'] or 'tasks'}" for c in st["commits"]]
    level = (st["levels"].get("code") or {}).get("level")
    if level:
        out += ["", f"Reviewed at level {level} by {', '.join(n for n, r in st['reviews']['code'].items() if r.get('head'))}."]
    out += [""] + [f"- not reviewed: {n}" for n in st["not_reviewed"]]
    path = engine.ws.logs(item.id) / "report.md"
    lc.write_text_atomic(path, "\n".join(out).rstrip() + "\n")
    return path


def why(project: Path, state: dict, item_id: str) -> str:
    """Every decision about an item: who or what, by which rule, with which critics and scores."""
    out = [item_id]
    for r in rows(project, "journal.jsonl"):
        if r["event"] == "decision" and r.get("item") in (item_id, item_id.split("/", 1)[1]):
            facts = ", ".join(f"{k}: {v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}" for k, v in r.items()
                              if k not in ("ts", "event", "item", "what", "config", "at"))
            out.append(f"{r['ts']}  {r['what']}  {facts}  (config {r['config']})")
    return "\n".join(out if len(out) > 1 else [item_id, "no decisions yet"])
