"""The loop: which item goes on, one step at a time, with everything saved around each step."""
from __future__ import annotations

import hashlib
import json
import secrets
import threading
import time
from pathlib import Path

import config as cf
import failures as fl
import gitwork as gw
import loopcore as lc
import plans as pl
import procs
import reporting
import review as rv
import steps
from work import Park, StopRun, Waiting, Work, text_hash
from takeover import take_over
from workspace import Workspace

SCHEMA = 2
BEAT_S = 5
EXIT_OK, EXIT_CONFIG, EXIT_PERSON, EXIT_STOPPED = 0, 2, 3, 130
COUNTERS = ("rounds", "prepares", "plan_reviews", "fixes", "syncs", "stall")
STARTS = {"prepare", "build"}  # the steps in which a builder begins on an item
PARKED_BY_REQUEST = {"approval", "person_task"}  # these have an inbox entry with a command of their own


# --------------------------------------------------------------------------- state

def new_state() -> dict:
    return {"schema": SCHEMA, "items": {}, "waits": {}, "removals": [], "kept": [], "base": None}


def load_state(project: Path) -> dict:
    path = lc.state_dir(project) / "state.json"
    if not path.exists():
        return new_state()
    state = json.loads(path.read_text(encoding="utf-8"))
    if state.get("schema") != SCHEMA:
        raise SystemExit(f"{path} was written by an older version of the loop, which this one cannot continue. "
                         "Start again with `run --fresh`; branches and files stay as they are")
    return state


def save_state(project: Path, state: dict) -> None:
    lc.write_json_atomic(lc.state_dir(project) / "state.json", state)


def new_item(item: pl.WorkItem) -> dict:
    return {"uid": secrets.token_hex(4), "item": vars(item), "status": "pending", "reason": None, "message": "",
            "step": "workspace", "seq": 1, "in_flight": None, "touched": time.time(), "ask_id": None,
            "branch": None, "worktree": None, "start": None, "base": None, "ready": False, "setup_files": [],
            "mode": "build", "group": "", "rounds": 0, "total_rounds": 0, "prepares": 0, "plan_reviews": 0, "fixes": 0, "syncs": 0,
            "stall": 0, "last_fp": None, "stuck": False, "stuck_for": None, "feedback": "", "advice": {}, "note": "", "said": "", "last_session": None,
            "told": "", "cause": "", "answers": [], "passed": None, "cut_off": False, "tasks": [], "started": False, "writes": [], "strays": [], "notes": [], "commits": [], "tree_ok": None, "staged": None,
            "approval": None, "asked": None, "rejected": None, "plan_from": None, "two_plans": None, "retry": False,
            "levels": {}, "raised": {}, "level_person": None, "reviews": {"plan": {}, "code": {}}, "not_reviewed": [],
            "marked": [], "loop": {}, "person": {}, "parked_at": None, "checked": None, "finalized": None, "final_files": [], "merged": None,
            "waits_on": [], "blocked": None}


# --------------------------------------------------------------------------- what the person asks for

def find_item(state: dict, ref: str) -> str:
    hits = [i for i in state["items"] if ref in (i, i.split("/", 1)[1])]
    if len(hits) != 1:
        raise ValueError(f"{'several items are' if hits else 'no item is'} named {ref!r}; known: {', '.join(state['items']) or 'none yet'}")
    return hits[0]


def apply_request(state: dict, inbox: lc.Inbox, req: dict) -> str:
    """Work a request of the person into the state, or raise ValueError when it makes no sense."""
    st = state["items"][find_item(state, req["item"])]
    what, name = req["command"], req["item"]
    if what in ("approve", "reject") and not req.get("task"):
        waits = st["status"] == "parked" and st["reason"] in ("approval", "plan_not_approved") or \
            (st["step"], st["reason"]) == ("approve_plan", "critic_errors")
        if not waits:
            raise ValueError(f"{name} does not wait for approval")
        if what == "approve":
            st["approval"] = {"by": "person", "hash": st["asked"], "at": req.get("at") or lc.now()}
        else:
            st["rejected"] = req["why"]
        inbox.close(st["ask_id"], f"{what}: {req.get('why', '')}")
        unpark(st)
        return f"{name}: plan {'approved' if what == 'approve' else 'rejected'}"
    if what in ("close", "reject"):
        task = st["person"].get(str(req["task"]))
        if not task or task["status"] != "open":
            raise ValueError(f"{name} has no open task {req['task']!r} for you")
        task.update(status="closed" if what == "close" else "rejected", note=req.get("why") or "")
        inbox.close(task["qid"], f"{what}: {task['note']}")
        if st["reason"] == "person_task":
            unpark(st)
        return f"{name}: task {req['task']} {task['status']}"
    if what == "level":
        st["level_person"] = {"level": req["level"], "why": req["why"]}
        return f"{name}: reviewed at level {req['level']} from now on"
    if what == "integrated":
        if not st["branch"]:
            raise ValueError(f"{name} has no branch")
        if st["status"] not in ("parked", "done") and st["step"] != "integrate":
            raise ValueError(f"{name} is still being worked on")
        for qid in [st["ask_id"], *(t["qid"] for t in st["person"].values() if t["status"] == "open")]:
            inbox.close(qid, "integrated")
        st.update(merged="person", status="done", reason=None, message="", ask_id=None)
        return f"{name}: counts as integrated"
    if what == "retry":
        if st["status"] != "parked":
            raise ValueError(f"{name} is not parked")
        inbox.close(st["ask_id"], "retried")
        retry(st)
        if req.get("why"):
            st["told"] = f"The person says: {req['why']}"
        return f"{name}: goes on"
    raise ValueError(f"unknown request {what!r}")


def unpark(st: dict) -> None:
    """`retry` has the item look for a plan that the person corrected in the checkout before they decided."""
    st.update(status="active", reason=None, message="", ask_id=None, retry=True)


def retry(st: dict) -> None:
    unpark(st)
    st.update({k: 0 for k in COUNTERS}, last_fp=None, stuck=False, stuck_for=None)
    for recs in st["reviews"].values():
        for rec in recs.values():
            rec["errors"] = {}


# --------------------------------------------------------------------------- the engine

class Engine:
    def __init__(self, project: Path, cfg: dict, state: dict, *, start=procs.run, clock=time.time, pause=time.sleep,
                 say=print, only: set[str] | None = None):
        self.project, self.cfg, self.state = project, cfg, state
        self.start, self.clock, self.pause, self.say, self.only = start, clock, pause, say, only
        self.ws = Workspace(project, cfg)
        self.inbox = lc.Inbox(project)
        self.lock = threading.RLock()
        self.waits = fl.Waits(state["waits"], cfg["limits"]["max_wait_hours"] * 3600)
        self.items: list[pl.WorkItem] = []
        self.now_doing: dict | None = None
        self.message = ""
        self.docker = None
        self.told: dict | None = None
        self._merged_seen: dict = {}
        self._config_text = self._read_config()
        self.config_hash = hashlib.sha256(json.dumps(cfg, sort_keys=True, default=str).encode()).hexdigest()[:12]

    # --- keeping

    def save(self) -> None:
        with self.lock:
            save_state(self.project, self.state)

    def decide(self, work: Work, what: str, **facts) -> None:
        lc.journal(self.project, "decision", item=work.item.id, what=what, config=self.config_hash, **facts)

    def measure(self, work: Work, kind: str, name: str, res: dict, before: float, role: dict | None) -> None:
        reporting.measure(self, work, kind, name, res, before, role)

    def item_report(self, work: Work) -> Path:
        return reporting.item_report(self, work)

    def refused(self, item_id: str) -> list[str]:
        """What the policy refused in the item's last agent session."""
        path = lc.state_dir(self.project) / "journal.jsonl"
        rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()[-300:] if '"refused"' in x] if path.exists() else []
        last = self.state["items"][item_id]["last_session"]
        return [f"{r['tool']} {r['input']}: {r['reason']}" for r in rows
                if r["event"] == "refused" and r["item"] == item_id and r["step"] == last][:20]

    def _read_config(self) -> str:
        path = self.project / cf.CONFIG_NAME
        return path.read_text(encoding="utf-8") if path.exists() else ""

    # --- the roadmap

    def discover(self) -> None:
        """Items in order: what the plans hold now, and what was started from a plan that has gone since."""
        items = pl.discover(self.project, self.cfg)
        have = {i.id for i in items}
        fields = pl.WorkItem.__dataclass_fields__
        for item_id, st in self.state["items"].items():
            if item_id not in have and st["status"] != "done" and st["branch"]:  # begun, so its branch holds the plan
                i = pl.WorkItem(**{k: v for k, v in st["item"].items() if k in fields})
                if pl.wanted(i, self.cfg):
                    items.append(i)
        finished = {k for k, v in self.state["items"].items() if v["status"] == "done"}
        self.items = pl.order(items, self.cfg["roadmap"], finished)
        self.later: dict[str, str] = {}
        for i in self.items:
            st = self.state["items"].setdefault(i.id, new_item(i))
            merged = st["status"] == "done" and self.is_merged(st)
            if st["status"] == "done" and self._has_new_tasks(i, st):
                if merged:
                    lc.journal(self.project, "started_over", item=i.id, why="new tasks")
                    st = self.state["items"][i.id] = new_item(i)
                else:
                    self.later[i.id] = st["branch"]
            if st["branch"]:  # its own version may be further than the checkout's
                known = {k: v for k, v in st["item"].items() if k in fields}
                for k, v in known.items():
                    if k not in ("depends_on", "validate_cmd", "finalize_cmd", "skip_if_complete"):  # today's config decides those
                        setattr(i, k, v)
            st["item"] = vars(i)

    def _has_new_tasks(self, item: pl.WorkItem, st: dict) -> bool:
        """Did the person add tasks to a list that was finished before?"""
        text = gw.file_at(self.project, "HEAD", item.tasks_file) if item.tasks_file else None
        open_ = [t.text for t in pl.read_tasks(text or "", item.section).tasks if not t.done]
        at = gw.resolve(self.project, st["merged"]) if st["merged"] and st["merged"] != "person" else None
        if st["reason"] == "skipped" or (at and gw.is_ancestor(self.project, at, "HEAD")):
            return bool(open_)  # the checkout has the ticks, so whatever is open was opened later
        return any(t not in st["tasks"] for t in open_)

    def mine(self) -> list[pl.WorkItem]:
        return [i for i in self.items if self.only is None or i.id in self.only]

    def base_ref(self) -> str:
        return self.cfg["workspace"]["base"] or self.state["base"]

    def tip(self, st: dict) -> str | None:
        return gw.resolve(self.project, f"refs/heads/{st['branch']}") if st["branch"] else None

    def is_merged(self, st: dict) -> bool:
        if st["merged"] or st["reason"] == "skipped":
            return True
        tip = self.tip(st)
        if tip is None:
            return False
        if tip == st["start"]:
            return st["status"] == "done"  # nothing to merge
        key = (tip, st["base"], gw.resolve(self.project, self.base_ref()))
        if key not in self._merged_seen:
            self._merged_seen[key] = gw.merge_state(self.project, st["base"], tip, self.base_ref())
        state, at = self._merged_seen[key]
        if state == gw.MERGED and st["status"] == "done":
            st["merged"] = at
        return state == gw.MERGED

    def open_items(self) -> list[str]:
        """Items that a builder started on, or that have a commit, and whose branch is not merged yet."""
        out = []
        for item_id, st in self.state["items"].items():
            tip = self.tip(st)
            if tip and (st["started"] or tip != st["start"]) and not self.is_merged(st):
                out.append(item_id)
        return out

    def starting_point(self, item: pl.WorkItem) -> str:
        """The commit a new item starts from. ValueError says why it has to wait."""
        states = {d: self.state["items"][d] for d in item.depends_on if d in self.state["items"]}
        waiting = [d for d, st in states.items() if st["status"] != "done"]
        if waiting:
            raise ValueError("waits for " + ", ".join(waiting))
        tips = {}
        for d, st in states.items():
            if self.is_merged(st):
                continue
            tip = self.tip(st)
            if tip is None:
                raise ValueError(f"the branch {st['branch']} of {d} is gone and its merge was not seen; if it is merged, say "
                                 f"`autoloop.py integrated {d}`")
            tips[st["branch"]] = tip
        heads = {b: t for b, t in tips.items() if not any(o != t and gw.is_ancestor(self.project, t, o) for o in tips.values())}
        if len(set(heads.values())) > 1:
            raise ValueError(f"starts from several branches; merge {' and '.join(sorted(heads))} into {self.base_ref()} first")
        start = next(iter(heads.values()), None) or gw.resolve(self.project, self.base_ref())
        name = next(iter(heads), None) or self.base_ref()
        self._plan_is_there(item, start, name)
        return start

    def _plan_is_there(self, item: pl.WorkItem, start: str, name: str) -> None:
        files = [p for p in dict.fromkeys([*item.context_files, *([item.tasks_file] if item.tasks_file else [])])
                 if (self.project / p).exists()]
        if not files:
            return
        out = gw.git(self.project, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames", "--", *files)
        dirty = [e[3:] for e in out.split("\0") if e]
        if dirty:
            raise ValueError("commit its plan first: " + ", ".join(dirty))
        for p in files:
            there, here = gw.file_at(self.project, start, p), gw.file_at(self.project, "HEAD", p)
            if there is None or pl.unticked(there) != pl.unticked(here or ""):
                raise ValueError(f"{name}, from which it starts, {'does not hold' if there is None else 'holds another version of'} "
                                 f"its plan {p}")

    # --- choosing

    def roles(self, st: dict) -> list[tuple[str, str | None]]:
        """The providers that the item's next step calls."""
        step, kind = st["step"], "plan" if st["step"] == "approve_plan" else "code"
        if step in ("prepare", "revise", "build", "fix"):
            agents = [self.cfg["builder"]]
        elif step == "review" or (step == "approve_plan" and self.cfg["approval"]["plan"] == "critic"):
            level = (st["levels"].get(kind) or {}).get("level", "normal")
            agents = rv.choose(self.cfg["critics"], self.cfg["review"]["levels"][level]) or []
        else:
            agents = []
        return [(a["provider"], cf.model_of(a)) for a in agents]

    def waits_until(self, st: dict, now: float) -> float | None:
        times = [self.state["waits"][s]["until"] for s in st["waits_on"] if s in self.state["waits"]]
        by_role = self.waits.until(self.roles(st), now)
        return max([t for t in [*times, by_role] if t and t > now], default=None)

    def choose(self) -> pl.WorkItem | None:
        """The first item in order that can go on; for the others, why not."""
        now, found = self.clock(), None
        full = None
        for item in self.mine():
            st = self.state["items"][item.id]
            st["blocked"] = None
            if st["status"] in ("done", "parked"):
                continue
            until = self.waits_until(st, now)
            if until:
                st.update(status="waiting", waits_on=st["waits_on"] or [
                    s for s in self.state["waits"] if any(fl.blocks(s, p, m) for p, m in self.roles(st))])
                continue
            if st["status"] == "waiting":
                st.update(status="active", waits_on=[])
            if st["branch"] is None and self._skip(item, st):
                continue
            # An approved plan has a branch already, but only its first round makes the item an open one.
            if st["branch"] is None or (st["step"] in STARTS and not st["started"]):
                full = self.open_items() if full is None else full
                if item.id not in full and len(full) >= self.cfg["limits"]["max_open_items"]:
                    st["blocked"] = f"limits.max_open_items is reached; merge or finish {', '.join(full)}"
                    continue
            if st["branch"] is None:
                try:
                    self.starting_point(item)
                except ValueError as exc:
                    st["blocked"] = str(exc)
                    continue
            found = found or item
        return found

    def _skip(self, item: pl.WorkItem, st: dict) -> bool:
        tasks = pl.read_tasks(gw.file_at(self.project, "HEAD", item.tasks_file) or "", item.section).tasks if item.tasks_file else []
        if item.skip_if_complete and tasks and all(t.done for t in tasks):
            st.update(status="done", reason="skipped", message="all tasks were done before the loop started")
            return True
        return False

    # --- one step

    def step(self, item: pl.WorkItem) -> None:
        st = self.state["items"][item.id]
        work = Work(self, item, st)
        before, step_id = st["in_flight"] or {}, work.step_id
        for pid, started in before.get("procs", []):
            procs.end_survivor(pid, started)
        resumed = bool(before) and not before.get("taking_over")
        st["status"] = "active"
        try:
            if st["retry"]:
                st["in_flight"] = {"id": step_id, "started": self.clock(), "procs": [], "taking_over": True}
                self.save()  # it may run workspace.setup, which a crash must be able to find
                take_over(work)
                if st["step"] == "fix" and work.head() != st["parked_at"]:
                    st["step"] = "final_checks"  # the person repaired it on the branch
                st["retry"] = False
            if st["step"] in STARTS and not st["started"] and not resumed:
                work.start_from_today()
            if st["step"] == "build" and not resumed and not work.approved():
                st["step"] = "approve_plan"
            if work.step_id != step_id:
                self.ws.drop_temp(self.ws.temp_of(step_id))
                step_id = work.step_id
            st["started"] = st["started"] or st["step"] in STARTS
            st["in_flight"] = {"id": work.step_id, "started": self.clock(), "procs": [], "resumed": resumed}
            st["touched"] = self.clock()
            self.now_doing = {"item": item.id, "title": item.title, "step": st["step"], "group": st["group"], "since": self.clock()}
            self.save()
            self.report()
            outcome = getattr(work, st["step"])()
            self._after(work, outcome)
        except Park as exc:
            self.park(work, exc.reason, exc.message)
        except Waiting as exc:
            self._wait(work, exc)
        except StopRun:
            self.ws.drop_temp(self.ws.temp_of(step_id))
            raise
        except (gw.GitError, OSError, ValueError, SystemExit, cf.yaml.YAMLError) as exc:  # a file nobody can read stops one item
            self.park(work, "error", f"{type(exc).__name__}: {exc}")
        finally:
            self.now_doing = None
        self.ws.drop_temp(self.ws.temp_of(step_id))
        self.save()
        self.report()

    def _after(self, work: Work, outcome: str) -> None:
        st, r = work.st, self.cfg["rounds"]
        done = st["step"]
        if done in ("build", "fix"):
            st.update(advice={}, stuck=False)
        if outcome in ("failed", "findings"):
            self._stall(st)
        facts = steps.Facts(
            needs_prepare=done == "workspace" and bool(work.item.tasks_file) and work.item.tasks_file not in work.docs(),
            has_open_group=not st["finalized"] and work.tasks().current() is not None,
            fixing=st["mode"] == "fix", prepares_left=st["prepares"] < 2,
            revises_left=st["plan_reviews"] < self.cfg["approval"]["max_rounds"],
            rounds_left=st["rounds"] < r["max"], fixes_left=st["fixes"] < r["max_fix"],
            stalled=st["stall"] >= r["stall_after"] and not st["stuck"], integrates=bool(self.cfg["integrate"]),
            finalized=bool(st["finalized"]))
        nxt, reason = steps.after(done, outcome, facts)
        lc.journal(self.project, "step", item=work.item.id, step=done, outcome=outcome, next=nxt, reason=reason)
        self.say(f"[{work.item.id}] {done}: {outcome}", flush=True)
        begins = nxt in ("fix", "revise") or reason in ("max_fixes", "stalled")
        if begins and done not in ("build", "fix", "check", "commit"):
            st.update(cause=st["feedback"], feedback="")  # why these rounds are needed, whatever fails in one of them
        st.update(in_flight=None, seq=st["seq"] + 1, waits_on=[])
        if nxt == steps.DONE:
            self.finish(work)
        elif nxt == steps.PARK:
            if reason in ("max_rounds", "max_fixes", "stalled"):  # a retry starts with a new round, not with the check
                st["step"] = "fix" if st["mode"] == "fix" or done in ("final_checks", "loop_tasks", "review") else "build"
            said = f"\n\nThe builder's last words:\n{st['said']}" if st["said"] and reason in ("max_rounds", "max_fixes", "stalled") else ""
            self.park(work, reason, work.unresolved() + said)
        else:
            st["step"] = nxt

    def _stall(self, st: dict) -> None:
        """The same problem several rounds in a row: ask the stuck advisors once, then stop."""
        fp = text_hash("".join(c for c in st["feedback"] if not c.isdigit()))  # times and line numbers change
        st["stall"] = st["stall"] + 1 if fp == st["last_fp"] else 0
        st["last_fp"] = fp
        helps = any("stuck" in a.get("when", ["plan"]) for a in self.cfg["advisors"])
        if st["stall"] >= self.cfg["rounds"]["stall_after"] and helps and st["stuck_for"] != fp:
            st.update(stuck=True, stuck_for=fp)

    def _wait(self, work: Work, exc: Waiting) -> None:
        st, now = work.st, self.clock()
        for scope, failure in exc.causes:
            if self.waits.add(scope, failure, now):
                st["status"] = "waiting"
                st["waits_on"] = sorted({*st["waits_on"], scope})
                self.say(f"[{work.item.id}] waits for {scope}: {failure.reason}", flush=True)
                lc.journal(self.project, "wait", item=work.item.id, scope=scope, reason=failure.reason,
                           until=self.state["waits"][scope]["until"])
                continue
            message = f"{scope} was not available for {self.cfg['limits']['max_wait_hours']} hours: {failure.reason}"
            for item in self.items:
                other = self.state["items"][item.id]
                if other is st or (other["status"] == "waiting" and scope in other["waits_on"]):
                    self.park(Work(self, item, other), "waited_too_long", message)
            return
        st["in_flight"] = None  # the same step again, and the attempt does not count

    def park(self, work: Work, reason: str, message: str) -> None:
        st = work.st
        st.update(status="parked", reason=reason, message=message, in_flight=None, waits_on=[])
        st["parked_at"] = self.tip(st)
        if st["parked_at"] == st["start"]:
            st["started"] = False  # nothing to merge, so it holds no place among the open items
        lc.journal(self.project, "parked", item=work.item.id, step=st["step"], reason=reason, message=message[:1000])
        self.say(f"[{work.item.id}] parked: {reason}", flush=True)
        if reason not in PARKED_BY_REQUEST:
            st["ask_id"] = self.inbox.add("parked", work.item.id, st["step"], f"{work.item.id} stopped at {st['step']} ({reason}): "
                                          f"{lc.tail(message, 3000)}\nRepair it, then `autoloop.py retry {work.item.id} [\"<advice>\"]`")
        self.save()
        self._leave(work)

    def finish(self, work: Work) -> None:
        st = work.st
        st.update(status="done", reason=None, message="", feedback="", cause="", told="")
        lc.journal(self.project, "item_done", item=work.item.id, branch=st["branch"], commit=work.head(), merged=st["merged"])
        self.say(f"[{work.item.id}] done on {st['branch']}", flush=True)
        self.save()
        self._leave(work)

    # --- cleaning up

    def _leave(self, work: Work) -> None:
        """The item is done or parked: the project's own cleanup, then the worktree."""
        st = work.st
        if not st["branch"] or not (work.wt / ".git").exists():
            return
        self._cleanup("after_item", work.wt, work.item.id, st)
        try:
            self._plan_removal(work.item.id, st)
        except (gw.GitError, OSError) as exc:
            work.note(f"the worktree stays: {exc}")

    def _plan_removal(self, item_id: str, st: dict) -> None:
        keep, wt = self.cfg["workspace"]["remove"], Path(st["worktree"] or "")
        if keep == "never" or not st["ready"] or (keep == "merged" and not self.is_merged(st)) or \
                (st["status"] == "parked" and st["reason"] == "person_task"):
            return
        perms = self.cfg["permissions"]
        allowed = [*perms["write_paths"], *perms["generated_paths"], *perms["deny_paths"], cf.decisions_file(self.cfg, st["item"]["name"]),
                   *([st["item"]["tasks_file"]] if st["item"].get("tasks_file") else [])]
        setup = set(st["setup_files"])
        c = gw.changes(wt, allowed, [], setup)
        if c.commit or c.outside:
            return  # unsaved work
        gw.move_aside(wt, c.strays, self.ws.logs(item_id) / "strays")
        st["ready"] = False
        self.state["removals"].append({"path": str(wt), "setup": sorted(setup), "item": item_id})
        self.save()
        self.ws.pending_removals(self.state)

    def _cleanup(self, moment: str, cwd: Path, item_id: str, st: dict | None) -> None:
        for n, line in enumerate(cf.command_list(self.cfg["cleanup"][moment]), 1):
            res = self.start(line, None, cwd, 900, self.ws.logs(item_id) / f"{moment}-{n}", shell=True, on_start=None,
                             env=self.ws.env(item_id))
            if res["code"]:
                text = f"cleanup.{moment} failed: {lc.tail(res['stdout'] + res['stderr'], 500)}"
                lc.journal(self.project, "cleanup_failed", item=item_id, message=text)
                if st is not None:
                    st["notes"].append(text)

    # --- the run

    def requests(self) -> None:
        for path, req in lc.take_requests(self.project):
            try:
                self.say(apply_request(self.state, self.inbox, req), flush=True)
                lc.journal(self.project, "decision", what=req.pop("command"), config=self.config_hash, by="person", **req)
            except (ValueError, KeyError) as exc:
                self.inbox.add("note", str(req.get("item", "*")), "request", f"a request could not be carried out: {exc}")
            self.save()
            path.unlink(missing_ok=True)
        for q in self.inbox.pending_answers():
            if q["kind"] == "parked":  # an answer to it is a retry with advice
                try:
                    apply_request(self.state, self.inbox, {"command": "retry", "item": q["item"], "why": q["answer"]})
                except ValueError:
                    pass
                self.inbox.consume([q["id"]])
                self.save()

    def _config_changed(self) -> None:
        text = self._read_config()
        if text != self._config_text:
            self._config_text = text
            lc.journal(self.project, "config_changed", in_force=self.config_hash)
            self.inbox.add("note", "*", "run", "autoloop.yaml was changed during a run; the change applies from the next run")

    def begin(self) -> None:
        now = gw.current_branch(self.project)
        on_ours = now if now in {st["branch"] for st in self.state["items"].values()} else None
        if not (on_ours and self.state["base"]):  # a finished branch would hold itself, and count as merged for good
            self.state["base"] = now or self.state["base"] or gw.resolve(self.project, "HEAD")
        self.discover()
        if on_ours and not self.cfg["workspace"]["base"]:
            raise StopRun(f"{on_ours} is checked out, a branch of the loop itself, so it cannot be what the items start from. "
                          "Check out your own branch, or set workspace.base")
        folder = lc.state_dir(self.project)
        lc.write_json_atomic(folder / "run-config.json", {"hash": self.config_hash, "at": lc.now(), "config": self.cfg})
        lc.journal(self.project, "run_start", config=self.config_hash, items=[i.id for i in self.mine()])
        self.ws.drop_temp()
        self.ws.old_logs(self.state, self.clock())
        self.docker = self.ws.docker_disk()
        for item_id, st in self.state["items"].items():
            for note in st["item"].get("notes") or []:
                self.inbox.once(f"{st['uid']} {note}", "note", item_id, "run", note)
            if st["ready"] and st["status"] == "done" and (Path(st["worktree"]) / ".git").exists():
                self._plan_removal(item_id, st)
        self.save()

    def run(self) -> int:
        """Until everything is done or only the person can go on."""
        beat = threading.Event()
        threading.Thread(target=self._heartbeat, args=(beat,), daemon=True).start()
        try:
            self.begin()
            code = self._loop()
            self._cleanup("after_run", self.project, "*", None)
            self.ws.drop_temp()
        except StopRun as exc:
            self.message, code = str(exc), EXIT_PERSON
            self.say(self.message, flush=True)
        finally:
            beat.set()
            self.save()
            self.report(running=False)
        return code

    def _loop(self) -> int:
        while True:
            self._config_changed()
            self.requests()
            self.ws.pending_removals(self.state)
            problem = self.ws.disk_problem()
            if problem:
                raise StopRun(problem)
            item = self.choose()
            if item:
                self.step(item)
                continue
            self.save()
            untils = [u for u in (self.waits_until(self.state["items"][i.id], self.clock()) for i in self.mine()
                                  if self.state["items"][i.id]["status"] == "waiting") if u]
            if not untils:
                return self._end()
            self.report()
            self.pause(max(0.0, min(BEAT_S, min(untils) - self.clock())))

    def _end(self) -> int:
        left = [i for i in self.mine() if self.state["items"][i.id]["status"] != "done"]
        lc.journal(self.project, "run_end", left=[i.id for i in left])
        later = {i.id: self.later[i.id] for i in self.mine() if i.id in self.later}
        if not left and not later:
            self.message = "everything is done"
            return EXIT_OK
        self.message = "only you can go on: " + "; ".join(
            f"{i.id}: {s['reason'] or s['blocked']}" for i in left for s in [self.state["items"][i.id]])
        if later:
            self.message = "; ".join(([self.message] if left else []) + [f"{i} has new tasks, which are built in the next run after {b} is merged"
                                                                        for i, b in later.items()])
        merge = [self.state["items"][i]["branch"] for i in self.open_items() if self.state["items"][i]["status"] == "done"]
        if merge:
            self.message += f". Branches to merge into {self.base_ref()}: {', '.join(merge)}"
        self.say(self.message, flush=True)
        return EXIT_PERSON

    # --- telling

    def report(self, running: bool = True) -> None:
        """Only from the main thread: the heartbeat must not read a state that is being changed."""
        with self.lock:
            self.told = reporting.status(self, running)
            reporting.write_all(self, self.told)

    def _heartbeat(self, end: threading.Event) -> None:
        while not end.wait(30):
            try:
                with self.lock:
                    if self.told:
                        reporting.beat(self)
            except OSError:
                continue  # the next beat tries again

