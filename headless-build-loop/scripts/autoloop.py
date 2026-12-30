#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["PyYAML==6.0.5"]
# ///
"""headless-build-loop: builds a roadmap of planned work unattended, one git worktree per item.

Per item: approve the plan -> build one task group per round, each in a new session -> check -> commit
-> final checks -> review by critics -> finalize -> optionally integrate with the project's own commands.

Exit codes: 0 everything is done, 2 the config is wrong or a run is going on, 3 only the person can go
on (see `status` or .autoloop/REPORT.md), 130 stopped.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as cf  # noqa: E402
import detect as dt  # noqa: E402
import engine as en  # noqa: E402
import gitwork as gw  # noqa: E402
import loopcore as lc  # noqa: E402
import plans as pl  # noqa: E402
import procs  # noqa: E402
import reporting  # noqa: E402
import review as rv  # noqa: E402
from workspace import Workspace  # noqa: E402

TEMPLATE = Path(__file__).resolve().parent.parent / "templates" / cf.CONFIG_NAME


def checked(project: Path) -> tuple[dict, list[str], list[str]]:
    cfg = cf.load(project)
    errors, warnings = cf.check(cfg)
    if not errors:
        more, hints = cf.check_project(project, cfg, ordered(project, cfg))
        errors, warnings = more, warnings + hints
    return cfg, errors, warnings


def _old_state(project: Path) -> list[str]:
    try:
        en.load_state(project)
        return []
    except SystemExit as exc:
        return [str(exc)]


def ordered(project: Path, cfg: dict) -> list[pl.WorkItem]:
    old = {} if _old_state(project) else en.load_state(project)["items"]
    return pl.order(pl.discover(project, cfg), cfg["roadmap"], {k for k, v in old.items() if v.get("status") == "done"})


# --------------------------------------------------------------------------- commands

def cmd_detect(project: Path, args) -> int:
    print(json.dumps(dt.detect(project), indent=2, ensure_ascii=False))
    return 0


def cmd_init(project: Path, args) -> int:
    target = project / cf.CONFIG_NAME
    if target.exists() and not args.force:
        print(f"{target} exists (use --force to overwrite)")
    else:
        text = TEMPLATE.read_text(encoding="utf-8")
        for key, value in (("plan", args.plan_approval), ("max_open_items", args.max_open_items)):
            if value is not None:
                text, n = re.subn(rf"(?m)^(  {key}: )\S+", rf"\g<1>{value}", text, count=1)
                assert n == 1, key
        if args.detected:
            found = dt.detect(project)["suggested"]
            if not found:
                print("nothing was found that holds open work", file=sys.stderr)
                return 2
            block = cf.yaml.safe_dump(found, sort_keys=False)
            text = re.sub(r"(?s)(# <work>\n).*?(# </work>\n)", lambda m: m.group(1) + block + m.group(2), text)
        lc.write_text_atomic(target, text)
        print(f"wrote {target}")
    ignore = project / ".gitignore"
    existing = ignore.read_text(encoding="utf-8") if ignore.exists() else ""
    if ".autoloop/" not in existing.split():
        with open(ignore, "a", encoding="utf-8") as fh:
            fh.write(("\n" if existing and not existing.endswith("\n") else "") + ".autoloop/\n")
        print("added .autoloop/ to .gitignore")
    return 0


def cmd_check(project: Path, args) -> int:
    cfg, errors, warnings = checked(project)
    errors += _old_state(project)
    for w in warnings:
        print(f"warning: {w}")
    for e in errors:
        print(f"error: {e}")
    if errors:
        return en.EXIT_CONFIG
    items = ordered(project, cfg)
    print(f"ok: {len(items)} work item(s), in this order")
    for n, i in enumerate(items, 1):
        print(f"  {n}. {i.id}" + (f"  <- {', '.join(i.depends_on)}" if i.depends_on else ""))
    return 0


def cmd_run(project: Path, args) -> int:
    cfg, errors, warnings = checked(project)
    errors += [] if args.fresh else _old_state(project)
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)
    for e in errors:
        print(f"error: {e}", file=sys.stderr)
    if errors:
        return en.EXIT_CONFIG
    if args.dry_run:
        return cmd_check(project, args)
    lock = lc.RunLock(project)
    if not lock.acquire():
        print(f"error: the loop already runs for this project: {lock.holder()}", file=sys.stderr)
        return en.EXIT_CONFIG
    try:
        state = _fresh(project, args.item) if args.fresh else en.load_state(project)
        engine = en.Engine(project, cfg, state)
        engine.discover()
        if args.item:
            engine.only = {pl.resolve_ref(r, engine.items, "--item") for r in args.item}
        if args.retry:
            for i in engine.mine():
                if state["items"][i.id]["status"] == "parked" and state["items"][i.id]["reason"] not in en.PARKED_BY_REQUEST:
                    print(en.apply_request(state, engine.inbox, {"command": "retry", "item": i.id}))
        code = engine.run()
        print(f"report: {lc.state_dir(project) / 'REPORT.md'}")
        return code
    finally:
        lock.release()


def _fresh(project: Path, refs: list[str] | None) -> dict:
    """Forget items. Their branches stay, and their worktrees are left for `clean`."""
    try:
        state = en.load_state(project)
    except SystemExit:
        old = lc.state_dir(project) / "state.json"
        old.replace(old.with_name("state.old.json"))
        return en.new_state()
    inbox = lc.Inbox(project)
    named = [i for i in state["items"] if any(r in (i, i.split("/", 1)[1]) for r in refs or [i])]
    for item_id in named:
        st = state["items"].pop(item_id)
        for q in inbox.all():
            if q["item"] == item_id and q["status"] == "open":
                inbox.close(q["id"], "started over")
        if st["worktree"] and Path(st["worktree"]).exists():
            state["kept"].append({"path": st["worktree"], "setup": st["setup_files"], "item": item_id})
    return state


def ask_loop(project: Path, req: dict) -> int:
    """Carry out a request of the person, or hand it to the loop when that is running."""
    lock, inbox = lc.RunLock(project), lc.Inbox(project)
    try:
        ours = lock.acquire()  # first: a loop that ends now has saved its last step by then
        state = en.load_state(project)
        said = en.apply_request(state, inbox if ours else _Quiet(), {**req, "at": lc.now()})
        if lock.fh is None:
            lc.request(project, req.pop("command"), **req)
            print("handed to the running loop")
        else:
            en.save_state(project, state)
            what = req.pop("command")
            lc.journal(project, "decision", what=what, by="person", config="-", **req)
            print(f"{said}; start the loop to go on")
        return 0
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        lock.release()


class _Quiet:
    """Stands in for the inbox when a request is only tried out."""

    def close(self, *_):
        pass


def cmd_approve(project: Path, args) -> int:
    return ask_loop(project, {"command": "approve", "item": args.item})


def cmd_reject(project: Path, args) -> int:
    task = {"task": args.words[0]} if len(args.words) > 1 else {}
    return ask_loop(project, {"command": "reject", "item": args.item, "why": args.words[-1], **task})


def cmd_close(project: Path, args) -> int:
    return ask_loop(project, {"command": "close", "item": args.item, "task": args.task, "why": args.note})


def cmd_level(project: Path, args) -> int:
    return ask_loop(project, {"command": "level", "item": args.item, "level": args.level, "why": args.why})


def cmd_integrated(project: Path, args) -> int:
    return ask_loop(project, {"command": "integrated", "item": args.item})


def cmd_retry(project: Path, args) -> int:
    return ask_loop(project, {"command": "retry", "item": args.item, "why": args.advice})


def cmd_status(project: Path, args) -> int:
    path = lc.state_dir(project) / "REPORT.md"
    print(path.read_text(encoding="utf-8") if path.exists() else "no run yet")
    return 0


def cmd_inbox(project: Path, args) -> int:
    for q in lc.Inbox(project).all():
        if q["status"] == "open" or args.all:
            more = f"\n    assumed: {q['default']}" if q.get("default") else ""
            more += f"\n    options: {', '.join(q['options'])}" if q.get("options") else ""
            print(f"{q['id']} [{q['status']}] {q['kind']} {q['item']}\n    {q['text']}{more}")
    return 0


def cmd_answer(project: Path, args) -> int:
    q = lc.Inbox(project).answer(args.id, args.text)
    st = en.load_state(project)["items"].get(q["item"], {})
    if q["kind"] not in ("question", "parked"):
        said = "noted and off the list. What a builder may do changes only in autoloop.yaml, from the next run"
    elif st.get("status") == "done" or (st.get("finalized") and q["kind"] == "question"):
        said = f"answered; {q['item']} is finished already, so nobody reads it any more: plan a new change if it matters"
    else:
        said = "answered; the loop takes it up in the next round of its item, and not later than before it is finished"
    print(f"{args.id} {said}")
    return 0


def cmd_metrics(project: Path, args) -> int:
    print(reporting.metrics_text(project))
    return 0


def cmd_why(project: Path, args) -> int:
    state = en.load_state(project)
    try:
        print(reporting.why(project, state, en.find_item(state, args.item)))
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_clean(project: Path, args) -> int:
    lock = lc.RunLock(project)
    if not lock.acquire():
        print(f"error: the loop is running: {lock.holder()}", file=sys.stderr)
        return en.EXIT_CONFIG
    try:
        state, ws = en.load_state(project), Workspace(project, cf.load(project))
        entries = {e["path"]: e for e in state["kept"] + state["removals"]}
        for item_id, st in state["items"].items():
            if st["worktree"] and Path(st["worktree"]).exists():
                entries[st["worktree"]] = {"path": st["worktree"], "setup": st["setup_files"], "item": item_id}
        gone = []
        for path, e in entries.items():
            if not Path(path).exists():
                gone.append(path)
                continue
            size = gw.folder_size(Path(path)) / 1024 ** 2
            try:
                if args.list:
                    said = "kept (--list)"
                else:
                    gw.remove_worktree(project, Path(path), set(e["setup"]))
                    gone.append(path)
                    said = "removed; its branch holds every commit"
            except (gw.GitError, OSError) as exc:
                said = f"kept: {exc}"
            print(f"{path}  {size:,.0f} MB  {e['item']}  {said}")
        state["kept"] = [e for e in state["kept"] if e["path"] not in gone]
        state["removals"] = [e for e in state["removals"] if e["path"] not in gone]
        for st in state["items"].values():
            if st["worktree"] in gone:
                st["ready"] = False
        ws.drop_temp()
        en.save_state(project, state)
        if not entries:
            print("no worktrees left")
        return 0
    finally:
        lock.release()


# --------------------------------------------------------------------------- command line

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", default=".", help="top folder of the git repository (default: the current folder)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def command(name: str, help_: str, *positional: tuple[str, dict]):
        p = sub.add_parser(name, help=help_)
        for arg, kw in positional:
            p.add_argument(arg, **kw)
        return p

    item = ("item", {"help": "id or name of the item"})
    command("detect", "show which plans the project holds, as JSON; changes nothing")
    p = command("init", "write autoloop.yaml from the template")
    p.add_argument("--force", action="store_true", help="overwrite an existing config")
    p.add_argument("--detected", action="store_true", help="fill in the work that `detect` finds")
    p.add_argument("--plan-approval", choices=("ask", "critic", "auto"), help="who approves a plan before it is built")
    p.add_argument("--max-open-items", type=int, help="how many unmerged items there may be")
    command("check", "check the config and show the items in order")
    p = command("run", "build the roadmap until it is done or only you can go on")
    p.add_argument("--item", action="append", help="only this item (repeatable)")
    p.add_argument("--retry", action="store_true", help="let parked items go on, with a corrected plan if you committed one")
    p.add_argument("--fresh", action="store_true", help="forget the state (of --item) and start on new branches")
    p.add_argument("--dry-run", action="store_true", help="only show the order")
    command("approve", "approve the plan of an item", item)
    command("reject", "reject a plan, or with a task number a task that was for you", item,
            ("words", {"nargs": "+", "metavar": "[task] why"}))
    command("close", "say that a task for you is done", item, ("task", {}), ("note", {"nargs": "?", "default": ""}))
    command("retry", "let a parked item go on", item, ("advice", {"nargs": "?", "default": ""}))
    command("level", "set the review level of an item", item, ("level", {"choices": rv.LEVELS}), ("why", {}))
    command("integrated", "say that an item is merged when the loop cannot see it", item)
    command("status", "show the last report")
    command("inbox", "show open questions").add_argument("--all", action="store_true")
    command("answer", "answer a question", ("id", {}), ("text", {}))
    command("metrics", "tokens, time, rounds and disk space per item and kind of step")
    command("why", "who or what approved and reviewed an item, by which rule", item)
    command("clean", "remove leftover worktrees without unsaved work").add_argument("--list", action="store_true", help="only list them")
    args = ap.parse_args(argv)
    if args.cmd == "reject" and len(args.words) > 2:
        ap.error("put the reason in quotes")
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    return globals()[f"cmd_{args.cmd}"](Path(args.project).resolve(), args)


if __name__ == "__main__":
    procs.stop_on_signals()
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("stopped; run again to continue", file=sys.stderr)
        sys.exit(en.EXIT_STOPPED)
