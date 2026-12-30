"""The steps of one item. Each returns an outcome for the table in steps.py, or raises Park, Waiting or StopRun."""
from __future__ import annotations

import concurrent.futures as futures
import hashlib
import json
import re
from pathlib import Path

import agents as ag
import config as cf
import failures as fl
import gitwork as gw
import loopcore as lc
import plans as pl
import review as rv

VALIDATOR_TIMEOUT_S = 900
FRAMEWORK_TIMEOUT_S = 600
SETUP_TIMEOUT_S = 3600
OUTPUT_CHARS = 4000


class Park(Exception):
    """Only the person can take this item further."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason, self.message = reason, message


class Waiting(Exception):
    """A provider or a connection is not available now. `causes` is a list of (scope, Failure)."""

    def __init__(self, causes: list[tuple[str, fl.Failure]]):
        super().__init__(causes[0][1].reason)
        self.causes = causes


class StopRun(Exception):
    """Nothing can go on until the person has done something, such as signing in."""


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()[:16]


class Work:
    def __init__(self, engine, item: pl.WorkItem, st: dict):
        self.e, self.item, self.st = engine, item, st
        self.cfg, self.project, self.ws = engine.cfg, engine.project, engine.ws

    # ----------------------------------------------------------------------- where things are

    @property
    def wt(self) -> Path:
        return Path(self.st["worktree"])

    @property
    def step_id(self) -> str:
        return f"{self.st['uid']}/{self.st['step']}-{self.st['seq']}"

    @property
    def setup(self) -> set[str]:
        return set(self.st["setup_files"])

    def log(self, name: str) -> Path:
        return self.ws.logs(self.item.id) / f"{self.st['seq']:04d}-{self.st['step']}" / name

    def head(self) -> str:
        sha = gw.resolve(self.project, f"refs/heads/{self.st['branch']}")
        if sha is None:
            raise Park("branch_gone", f"the branch {self.st['branch']} no longer exists")
        return sha

    def base_ref(self) -> str:
        return self.e.base_ref()

    # ----------------------------------------------------------------------- the plan, as committed on the branch

    def docs(self, rev: str | None = None) -> dict[str, str]:
        rev = rev or self.head()
        files = [*self.item.context_files, *([self.item.tasks_file] if self.item.tasks_file else [])]
        found = {p: gw.file_at(self.project, rev, p) for p in dict.fromkeys(files)}
        return {p: t for p, t in found.items() if t is not None}

    def plan_hash(self, rev: str | None = None) -> str:
        return plan_hash(self.docs(rev))

    def tasks(self) -> pl.TaskList:
        text = gw.file_at(self.project, self.head(), self.item.tasks_file) if self.item.tasks_file else None
        return pl.read_tasks(text or "", self.item.section)

    def marked(self) -> list[dict]:
        """Tasks for the loop and the person; kept in the state, because archiving moves the list."""
        if not self.st["finalized"]:
            self.st["marked"] = [{"id": t.id, "text": t.text, "loop": t.loop, "person": t.person}
                                 for t in self.tasks().marked() if not t.done]
        return self.st["marked"]

    def reread(self) -> None:
        """The plan's files after a round that may have added some."""
        found = pl.find(self.wt, self.cfg, self.item)
        if found:
            found.depends_on = self.item.depends_on
            self.item = found
            self.st["item"] = vars(found)

    # ----------------------------------------------------------------------- running something

    def run(self, argv, name: str, *, kind: str, timeout: float, prompt: str | None = None, cwd: Path | None = None,
            shell: bool = False, role: dict | None = None, env: dict | None = None) -> dict:
        temp = self.ws.temp_for(self.step_id)
        before = self.ws.free_gb(self.wt)
        res = self.e.start(argv, prompt, cwd or self.wt, timeout, self.log(name), shell=shell, on_start=self._started,
                           env={**self.ws.env(self.item.id, temp), **(env or {})})
        if res.get("stopped"):
            raise KeyboardInterrupt
        self.e.measure(self, kind, name, res, before, role)
        return res

    def _started(self, pid: int, started: str | None) -> None:
        with self.e.lock:
            if self.st["in_flight"]:
                self.st["in_flight"]["procs"].append([pid, started])
                self.e.save()

    def ask(self, role: dict, argv: list[str], prompt: str | None, name: str, kind: str, timeout: float) -> tuple[dict, fl.Failure | None]:
        """One call to an agent. A returned failure is failed work; the other kinds are raised."""
        res = self.run(argv, name, kind=kind, timeout=timeout, prompt=prompt, role=role)
        failure = fl.classify(res, role.get("wait_patterns") or (), role.get("person_patterns") or ())
        provider, model = role["provider"], cf.model_of(role)
        if failure is None:
            with self.e.lock:
                self.e.waits.succeeded(provider, model)
        elif failure.kind == fl.WAIT:
            raise Waiting([(fl.scope(provider, model, failure), failure)])
        elif failure.kind == fl.PERSON:
            raise StopRun(f"{provider} needs you: {failure.reason}. Sign in or repair it, then run the loop again")
        return res, failure

    def shell(self, line: str, name: str, kind: str, timeout: float, cwd: str = ".", env: dict | None = None) -> str | None:
        """Run a line that the person wrote. None when it succeeds, else what to tell."""
        res = self.run(line, name, kind=kind, timeout=timeout, cwd=self.wt / cwd, shell=True, env=env)
        return None if res["code"] == 0 else _output(name, res)

    def framework(self, cmd, name: str, kind: str, timeout: float = FRAMEWORK_TIMEOUT_S, env: dict | None = None,
                  cwd: Path | None = None) -> dict:
        """Run a command with names from a plan in it: never through a shell."""
        fill = {"{name}": self.item.name, "{id}": self.item.id, "{branch}": self.st["branch"], "{base}": self.base_ref()}
        argv = cf.argv(cmd)
        for key, value in fill.items():
            argv = [a.replace(key, value) for a in argv]
        return self.run(argv, name, kind=kind, timeout=timeout, env=env, cwd=cwd)

    # ----------------------------------------------------------------------- the worktree

    def ensure(self) -> None:
        """The item's worktree, made again from its branch when it was removed."""
        self.head()
        if (self.wt / ".git").exists() and self.st["ready"]:
            return
        self.st["ready"] = False
        state = self.e.state
        ours = [r for r in state["removals"] if r["path"] == str(self.wt)]
        if ours and self.wt.exists() and not (self.wt / ".git").exists():
            gw.remove_worktree(self.project, self.wt)  # a removal that was interrupted
        state["removals"] = [r for r in state["removals"] if r not in ours]
        if not (self.wt / ".git").exists():
            gw.add_worktree(self.project, self.wt, self.st["branch"], self.st["start"])
        before = {p for p, _ in gw.status(self.wt)}
        for n, line in enumerate(cf.command_list(self.cfg["workspace"]["setup"]), 1):
            problem = self.shell(line, f"setup-{n}", "setup", SETUP_TIMEOUT_S)
            if problem:
                gw.restore(self.wt, self._changed_since(before))
                raise Park("workspace_failed", problem)
        tracked = self._changed_since(before)
        if tracked:
            gw.restore(self.wt, tracked)  # so that a corrected setup starts clean
            raise Park("workspace_failed", "workspace.setup changes tracked files: " + ", ".join(tracked))
        changed = gw.status(self.wt)
        self.st.update(setup_files=[p for p, is_tracked in changed if not is_tracked], ready=True)
        self.e.save()

    def _changed_since(self, before: set[str]) -> list[str]:
        return [p for p, tracked in gw.status(self.wt) if tracked and p not in before]

    def allowed(self) -> list[str]:
        perms = self.cfg["permissions"]
        return [*perms["write_paths"], *perms["generated_paths"], cf.decisions_file(self.cfg, self.item.name),
                *([self.item.tasks_file] if self.item.tasks_file else [])]

    def look(self, allowed: list[str] | None = None, builder: bool = True) -> gw.Changes:
        """The changed files. One that nobody may touch stops the item. Only the loop's own commands may write protected_paths."""
        perms = self.cfg["permissions"]
        c = gw.changes(self.wt, self.allowed() if allowed is None else allowed, perms["deny_paths"], self.setup,
                       perms["protected_paths"] if builder else ())
        if c.protected:
            raise Park("protected_file", "a protected file was changed: " + ", ".join(c.protected))
        new = [p for p in c.strays if p not in self.st["strays"]]
        if new:
            self.st["strays"] += new
            self.note("not committed, because they are outside the allowed paths: " + ", ".join(new[:20]))
        return c

    def note(self, text: str) -> None:
        self.st["notes"].append(f"{self.st['step']}: {text}")

    def tidy(self, why: str) -> None:
        """Put back what a command changed in files that it had no business with."""
        c = self.look()
        changed = c.commit + c.outside
        tracked = [p for p, is_tracked in gw.status(self.wt) if is_tracked and p in changed]
        gw.restore(self.wt, tracked)
        gw.move_aside(self.wt, c.strays + [p for p in c.commit if p not in tracked], self.ws.logs(self.item.id) / "strays")
        if changed:
            self.note(f"{why} changed files, which were put back: " + ", ".join(changed[:20]))

    def clean_start(self) -> None:
        """Before a step that expects only committed work: somebody's uncommitted work is never thrown away."""
        c = self.look()
        if (c.commit or c.outside) and (self.st["in_flight"] or {}).get("resumed"):  # left by a check that was cut off
            patch = self._set_aside("cut-off")
            self.note(f"the loop was stopped during this step; the changes it found are in {patch}")
            c = self.look()
        if c.commit or c.outside:
            raise Park("uncommitted_changes", f"{self.wt} holds uncommitted changes: {', '.join((c.commit + c.outside)[:10])}. "
                       "Commit them on the item's branch or undo them, then retry")
        gw.move_aside(self.wt, c.strays, self.ws.logs(self.item.id) / "strays")

    def already(self) -> str | None:
        """The commit that this step made before the loop was stopped, if it got that far."""
        if not self.st["in_flight"] or not self.st["in_flight"].get("resumed"):
            return None
        if (self.wt / ".git").exists():
            gw.abort_merge(self.wt)
        return gw.commit_of_step(self.project, self.st["start"], self.step_id, self.st["branch"])

    # ----------------------------------------------------------------------- steps: plan

    def workspace(self) -> str:
        st = self.st
        if not st["branch"]:
            start = self.e.starting_point(self.item)
            st["branch"] = gw.free_branch(self.project, cf.branch_name(self.cfg, self.item))
            st.update(start=start, base=start, worktree=str(self.ws.path(st["branch"])))
            self.e.save()  # before the branch exists, so that a crash leaves no branch nobody knows
        if gw.resolve(self.project, f"refs/heads/{st['branch']}") is None:
            gw.git(self.project, "branch", "--no-track", st["branch"], st["start"])
        st["plan_from"] = self.plan_hash()
        return "ok"

    def _plan_round(self, phase: str) -> str:
        if self.already():
            self.ensure()
            self.reread()
            return "ok"
        self.ensure()
        res, failure, policy = self._builder(phase)
        if failure:
            return self.fail(f"The session failed: {failure.reason}")
        c = self.look(policy.write)
        problems = []
        if c.outside:
            gw.restore(self.wt, c.outside)
            problems.append("Files changed that this round may not touch: " + ", ".join(c.outside))
        path = self.wt / self.item.tasks_file
        found = pl.read_tasks(path.read_text(encoding="utf-8"), self.item.section) if path.exists() else None
        if not found or not found.tasks:
            problems.append(f"{self.item.tasks_file} is missing or has no `- [ ]` tasks")
        else:
            problems += found.unknown_commands(self.cfg["task_commands"] or {})
        problems = problems or [p for p in [self._ignored_files() or self._framework_check()] if p]
        if problems:
            return self.fail("\n".join(problems))
        ok, out = gw.commit(self.wt, c.commit, self._message("plan"), self.step_id, self.log("commit"))
        if not ok:
            return self.fail(f"The commit was refused:\n```\n{lc.tail(out)}\n```")
        self._round_done()
        self.reread()
        return "ok"

    def _round_done(self) -> None:
        """What the committed round was told and what it wrote is dealt with."""
        self.e.inbox.consume(self.st["answers"])
        self.st.update(feedback="", writes=[], answers=[])

    def prepare(self) -> str:
        outcome = self._plan_round("prepare")
        self.st["prepares"] += 1  # only now: a wait or a stop is no attempt
        return outcome

    def revise(self) -> str:
        return self._plan_round("revise")

    def approve_plan(self) -> str:
        st, mode = self.st, self.cfg["approval"]["plan"]
        docs, tasks = self.docs(), self.tasks()
        now = plan_hash(docs)
        problems = tasks.unknown_commands(self.cfg["task_commands"] or {})
        if not tasks.tasks:
            problems.append(f"{self.item.tasks_file} has no tasks")
        if problems:
            raise Park("plan_problem", "; ".join(problems))
        self.set_level("plan", *rv.plan_level(self.cfg["review"]["rules"], docs))
        if st["rejected"]:
            why, st["rejected"] = st["rejected"], None
            st["feedback"] = f"The person rejected the plan: {why}"
            return "rejected"
        if self.approved():
            self._settled()
            return "approved"
        st["asked"] = now
        if mode == "ask":
            st["ask_id"] = self.e.inbox.once(
                f"approve {self.step_id}", "approval", self.item.id, st["step"],
                f"Approve the plan of {self.item.id} ({len(tasks.tasks)} tasks, branch {st['branch']}): "
                f"`autoloop.py approve {self.item.id}` or `autoloop.py reject {self.item.id} \"<why>\"`")
            return "ask"
        by = {"by": "auto"}
        if mode == "critic":
            self.ensure()  # the critics run in it
            outcome = self._review("plan", lambda rec: rv.plan_packet(docs, rec, self._part()), "", self.head())
            recs = self._records("plan")
            need = self.cfg["approval"]["pass_score"]
            low = [f"{n} gives the plan {r['score']:g} out of 10" for n, r in recs.items() if r["score"] < need] if outcome == "ok" else []
            if outcome == "error":
                return "error"
            if outcome == "findings" or low:
                st["plan_reviews"] += 1
                if low:  # without a blocking finding the critic's other findings say what is missing
                    st["feedback"] = "\n".join([x.split(" gives")[0] + ": the plan is not good enough yet" for x in low]
                                               + [self._findings(recs, all_=True)])
                self.e.decide(self, "plan_refused", critics={n: r["score"] for n, r in recs.items()})
                return "refused"
            by = {"by": "critic", "critics": {n: r["score"] for n, r in recs.items()}, "pass_score": need}
        st["approval"] = {**by, "hash": now, "at": lc.now()}
        self.e.decide(self, "plan_approved", **by, level=st["levels"]["plan"])
        self._settled()
        return "approved"

    def _settled(self) -> None:
        """What was wrong with the plan is dealt with; advice that came with a retry stays."""
        self.st["cause"] = ""

    def unresolved(self) -> str:
        """Why this round is needed, and what went wrong in the round before."""
        return "\n\n".join(x for x in (self.st["told"], self.st["cause"], self.st["feedback"]) if x)

    def approved(self) -> bool:
        return bool(self.st["approval"]) and self.st["approval"]["hash"] == self.plan_hash()

    def import_plan(self) -> None:
        """On a retry: take over a plan that the person corrected in the checkout since."""
        st = self.st
        if not st["branch"] or not st["plan_from"] or st["finalized"]:
            return
        found = pl.find(self.project, self.cfg, self.item)
        if not found:
            return
        old = self.item
        self.item = found
        theirs = self.docs(gw.resolve(self.project, "HEAD"))
        self.item = old
        known = [p for p in self.docs(st["start"]) if p != old.tasks_file or p in theirs]
        if plan_hash(theirs) == st["plan_from"]:
            return
        ours = {p: t for p, t in self.docs().items() if p in known}
        both = {"theirs": plan_hash(theirs), "ours": plan_hash(ours)}
        seen, st["two_plans"] = st["two_plans"], None
        if both["ours"] == both["theirs"] or (seen and seen["theirs"] == both["theirs"] and seen["ours"] != both["ours"]):
            # The same on both sides, or the person brought the two together on the branch since they were told.
            self.ensure()
            self.reread()
            st.update(plan_from=both["theirs"], step=self._first_step(), checked=None, mode="build")
            return
        if both["ours"] != st["plan_from"]:
            st["two_plans"] = both
            raise Park("two_plans", f"the plan was changed on {st['branch']} and in your checkout "
                       f"({gw.resolve(self.project, 'HEAD')[:10]}). Bring them together on the branch and commit that, or undo yours in the checkout; then retry")
        self.ensure()
        gone = [p for p in known if p not in theirs]
        for path, text in theirs.items():
            now = gw.file_at(self.project, self.head(), path)
            target = self.wt / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((pl.keep_ticks(text, now) if path == found.tasks_file and now else text).encode("utf-8", "surrogateescape"))
        for path in gone:
            (self.wt / path).unlink(missing_ok=True)
        ok, out = gw.commit(self.wt, [*theirs, *gone], self._message("corrected plan"), self.step_id + "-plan", self.log("commit"))
        if not ok:
            raise Park("plan_problem", f"the corrected plan could not be committed: {lc.tail(out)}")
        self.reread()
        st.update(plan_from=plan_hash(theirs), step=self._first_step(), approval=None, feedback="", cause="", checked=None, mode="build")

    def _first_step(self) -> str:
        """Where an item with a corrected plan goes on: a list of tasks may still have to be written."""
        return "prepare" if self.item.tasks_file and self.item.tasks_file not in self.docs() else "approve_plan"

    # ----------------------------------------------------------------------- steps: build

    def build(self) -> str:
        self.st["mode"] = "build"
        self.ensure()
        tasks = self.tasks()
        group = tasks.current()
        if group is None:
            return "ok"
        self.st["group"] = tasks.groups[group]
        listed = "\n".join(f"- [ ] {t.text}" for t in tasks.open_in(group))
        advice = self._advice(listed)
        _, failure, _ = self._builder("build", round_no=self.st["rounds"] + 1, tasks=tasks, group=group, advice=advice)
        self.st["rounds"] += 1
        self.st["total_rounds"] += 1
        return self.fail(f"The session failed: {failure.reason}") if failure else "ok"

    def fix(self) -> str:
        self.st["mode"] = "fix"
        self.ensure()
        advice = self._advice("(all tasks are done; this round repairs what is listed below)")
        _, failure, _ = self._builder("fix", round_no=self.st["fixes"] + 1, advice=advice)
        self.st["fixes"] += 1
        self.st["total_rounds"] += 1
        return self.fail(f"The session failed: {failure.reason}") if failure else "ok"

    def _builder(self, phase: str, **kw):
        st, b = self.st, self.cfg["builder"]
        policy = ag.builder_policy(self.cfg, self.item, self.wt, phase, self.ws.temp_for(self.step_id))
        log = self.log("builder")
        log.parent.mkdir(parents=True, exist_ok=True)
        argv = ag.builder_argv(self.cfg, self.item, policy, phase, self.project, log, self.step_id)
        answers = [a for a in self.e.inbox.pending_answers(self.item.id) if a["kind"] == "question"]
        interrupted, st["cut_off"] = st["cut_off"] or bool((st["in_flight"] or {}).get("resumed")), True
        prompt = ag.builder_prompt(self.cfg, self.item, phase, handover=self._handover(), feedback=self.unresolved(),
                                   answers=answers, interrupted=interrupted, **kw)
        res, failure = self.ask(b, argv, prompt, "builder", phase, self.cfg["rounds"]["timeout_s"])
        st["cut_off"] = False  # a usage limit does not get here
        st["answers"] = [a["id"] for a in answers]  # taken off the list with the commit; a round that fails gets them again
        if failure and failure.reason.startswith(fl.DEFERRED):
            self.e.inbox.once(f"{self.item.id} {failure.reason}", "permission", self.item.id, phase,
                              f"{failure.reason}. The builder's session ended there. Change that hook if the call should run unattended.")
        note = Path(f"{log}.note.md")
        st["note"] = note.read_text(encoding="utf-8") if note.exists() else ""
        st["said"] = lc.tail(ag.answer_text(res), 1500)  # for the person only
        st["last_session"] = self.step_id
        writes = Path(f"{log}.writes")
        if writes.exists():  # kept until the commit, for a file that git ignores may be named in an earlier round
            st["writes"] = sorted({*st["writes"], *writes.read_text(encoding="utf-8").splitlines()})
        return res, failure, policy

    def _handover(self) -> str:
        st, parts = self.st, []
        if st["commits"]:
            parts.append("Finished: " + "; ".join(f"{c['group'] or 'tasks'} ({c['sha'][:10]})" for c in st["commits"][-10:]))
        if st["strays"]:
            parts.append("Untracked files outside the allowed paths, which are never committed: " + ", ".join(st["strays"][:20]))
        refused = self.e.refused(self.item.id)
        if refused:
            parts.append("Refused in the last round, so take another route:\n" + "\n".join(f"- {r}" for r in refused))
        if st["note"]:
            parts.append("Note from the last session:\n" + st["note"])
        return "\n".join(parts)

    def _advice(self, tasks: str) -> str:
        """Advisors for this round. Answers survive a wait for one of them."""
        st = self.st
        reasons = {"every_round"} | ({"stuck"} if st["stuck"] else set())
        if st["mode"] == "build" and st["rounds"] == 0 and not st["commits"]:
            reasons.add("plan")
        chosen = [a for a in self.cfg["advisors"] if set(a.get("when", ["plan"])) & reasons and a["name"] not in st["advice"]]

        def one(a: dict) -> None:
            log = self.log(f"advisor-{lc.safe_id(a['name'])}")
            argv, prompt = ag.tool_argv(a, ag.advisor_prompt(a, self.item, ", ".join(sorted(reasons)), self.unresolved(), tasks), log)
            res, failure = self.ask(a, argv, prompt, log.name, "advice", a.get("timeout", VALIDATOR_TIMEOUT_S))
            text = f"(advisor failed: {failure.reason})" if failure else ag.answer_text(res).strip()
            with self.e.lock:
                st["advice"][a["name"]] = text[:ag.ADVICE_CHARS]
                self.e.save()

        self._together(one, chosen)
        return "\n\n".join(f"### {n}\n{t}" for n, t in st["advice"].items())

    @staticmethod
    def _together(call, roles: list) -> None:
        """Call for each role at the same time, let all of them end, then raise what went wrong."""
        if not roles:
            return
        with futures.ThreadPoolExecutor(max_workers=len(roles)) as pool:
            errors = [x for x in (f.exception() for f in [pool.submit(call, r) for r in roles]) if x]
        waiting = [x for x in errors if isinstance(x, Waiting)]
        for x in errors:
            if x not in waiting:
                raise x
        if waiting:
            raise Waiting([c for w in waiting for c in w.causes])

    def check(self) -> str:
        """The cheapest check first, and stop at the first failure."""
        st, building = self.st, self.st["mode"] == "build"
        self.ensure()
        tasks = self.tasks()
        group = tasks.current() if building else None
        problems = self._plan_changes(group)
        if problems:
            return self.fail("The plan may not be changed; it was put back:\n" + "\n".join(f"- {p}" for p in problems))
        now = pl.read_tasks((self.wt / self.item.tasks_file).read_text(encoding="utf-8"), self.item.section)
        if group is not None and now.open_in(group):
            return self.fail("Tasks still open:\n" + "\n".join(f"- [ ] {t.text}" for t in now.open_in(group)))
        problem = self._file_problems()
        before = None if problem else gw.staged_tree(self.wt, self.look().commit)
        problem = problem or self._framework_check() or self._validators("round") or self._file_problems()
        if problem:
            return self.fail(problem)
        c = self.look()  # a check that changed a file ran after others that had passed
        st["clean_check"] = not c.strays and gw.staged_tree(self.wt, c.commit) == before
        return "ok"

    def _plan_changes(self, group: int | None) -> list[str]:
        file = self.item.tasks_file
        before, path = gw.file_at(self.project, self.head(), file) or "", self.wt / file
        now = path.read_bytes().decode("utf-8", "replace") if path.exists() else ""
        out = pl.forbidden_changes(before, now, group, self.item.section)
        docs = [p for p, _ in gw.status(self.wt) if p in self.item.context_files and p != file]
        out += [f"plan document changed: {p}" for p in docs]
        if out:
            tracked = [p for p, t in gw.status(self.wt) if t and p in (*docs, file)]
            gw.restore(self.wt, tracked)
        return out

    def _file_problems(self) -> str | None:
        c = self.look()
        if c.outside:
            gw.restore(self.wt, c.outside)
            return "Files changed outside the allowed paths; they were put back: " + ", ".join(c.outside)
        return self._ignored_files()

    def _ignored_files(self) -> str | None:
        rel = [gw.relative(self.wt, p) for p in self.st["writes"]]
        lost = gw.ignored(self.wt, [p for p in rel if p and (self.wt / p).is_file()])
        if lost:
            return ("Files written that git ignores, so they would be neither committed nor reviewed: " + ", ".join(lost)
                    + ". Put them elsewhere, or record why they are not needed and delete them with an allowed command")
        return None

    def _framework_check(self) -> str | None:
        for cmd in cf.command_list(self.item.validate_cmd):
            res = self.framework(cmd, f"{self.item.kind}-validate", "check")
            if res["code"]:
                return _output(f"{self.item.kind} validation", res)
        return None

    def _validators(self, *moments: str) -> str | None:
        for v in self.cfg["validators"]:
            if v.get("at", "round") in moments:
                name = f"validator-{lc.safe_id(v['name'])}"
                res = self.run(v["run"], name, kind="check", timeout=v.get("timeout", VALIDATOR_TIMEOUT_S),
                               cwd=self.wt / v.get("cwd", "."), shell=True)
                if res["code"]:
                    return _output(v["name"], res)
        return None

    def commit(self) -> str:
        st = self.st
        title = "fix" if st["mode"] == "fix" else st["group"]
        sha = self.already()
        if not sha:
            self.ensure()
            c = self.look()
            st["staged"] = gw.staged_tree(self.wt, c.commit)
            self.e.save()
            ok, out = gw.commit(self.wt, c.commit, self._message(title), self.step_id, self.log("commit"))
            if not ok:
                return self.fail(f"The project's commit hook refused the commit:\n```\n{lc.tail(out)}\n```")
            sha = out
        if sha:
            st["commits"].append({"group": title, "sha": sha})
        head = self.head()
        self._round_done()
        tree = gw.tree(self.project, head)
        st["tree_ok"] = tree if st.pop("clean_check", False) and tree == st["staged"] else None  # a commit hook may change files
        if st["mode"] == "build":  # a fix that did not help is the same problem again, whatever it committed
            st.update(stall=0, last_fp=None)
        st.update(rounds=0, cause="", told="", advice={}, stuck=False)
        return "ok"

    def _message(self, group: str) -> str:
        text = self.cfg["workspace"]["commit_message"]
        for key, value in (("title", self.item.title), ("name", self.item.name), ("id", self.item.id), ("group", group or "tasks")):
            text = text.replace(f"{{{key}}}", value)
        return text

    # ----------------------------------------------------------------------- steps: the finished item

    def final_checks(self) -> str:
        self.ensure()
        if not self.st["finalized"]:
            self.reread()
            if self.tasks().current() is not None or not self.approved():
                return "unbuilt"
        self.clean_start()
        done = self.st["tree_ok"] == gw.tree(self.wt, "HEAD")  # the same files passed the round's checks already
        problem = None if done or self.st["finalized"] else self._framework_check()
        moments = (["end"] if done else ["round", "end"]) + (["finalize"] if self.st["finalized"] else [])
        problem = problem or self._validators(*moments)
        self.tidy("a check")
        if problem:
            self.st["tree_ok"] = None
            return self.fail(problem)
        self.st["passed"] = self.head()
        return "ok"

    def loop_tasks(self) -> str:
        self.ensure()
        head = self.head()
        if head != self.st["passed"]:
            return "changed"
        for t in self.marked():
            have = self.st["loop"].get(t["id"])
            if t["loop"] is None or (have and have["commit"] == head and have["ok"]):
                continue
            cmd = self.cfg["task_commands"].get(t["loop"])
            if cmd is None:
                raise Park("plan_problem", f"the config has no task_commands.{t['loop']}, which task {t['id']} names")
            cmd = cmd if isinstance(cmd, dict) else {"run": cmd}
            res = self.run(cmd["run"], f"task-{t['loop']}", kind="loop_task", timeout=cmd.get("timeout", VALIDATOR_TIMEOUT_S), shell=True)
            self.st["loop"][t["id"]] = {"commit": head, "ok": res["code"] == 0, "name": t["loop"],
                                        "output": lc.tail(res["stdout"] + res["stderr"], OUTPUT_CHARS)}
            self.tidy(f"the command `{t['loop']}`")
            if res["code"]:
                return self.fail(_output(f"task {t['id']} ({t['loop']})", res))
        return "ok"

    def review(self) -> str:
        head, st = self.head(), self.st
        if head != st["passed"]:
            return "changed"
        self.ensure()
        self._new_base(head)
        denied = self.cfg["permissions"]["deny_paths"]
        final = self._as_finalized(head)
        files = [f for f in rv.diff(self.wt, st["base"], head) if f.path not in final]
        hidden = [f.path for f in files if rv.glob_match(f.path, denied) or (f.old and rv.glob_match(f.old, denied))]
        if hidden:
            raise Park("protected_file", "the change holds protected files: " + ", ".join(hidden))
        if self.cfg["critics"]:
            self.set_level("code", *rv.level_by_rule(self.cfg["review"]["rules"], [f.path for f in files], sum(f.added for f in files)))
            docs = {} if st["finalized"] else self.docs()
            facts = "The project's checks passed on this version."
            results = [f"Task {i} ran `{r['name']}`. End of its output:\n```\n{r['output']}\n```" for i, r in st["loop"].items()]

            def packet(rec: dict) -> rv.Packet:
                p = rv.code_packet(self.wt, st["base"], head, rec, docs, self._part(), self.cfg["review"]["exclude"], denied, final)
                st["not_reviewed"] = p.not_reviewed
                return p

            outcome = self._review("code", packet, "\n".join([facts, *results]), head)
            if outcome != "ok":
                return outcome
            self.e.decide(self, "code_reviewed", level=st["levels"]["code"], commit=head, critics=list(self._records("code")))
        st.update(checked=head, stall=0, last_fp=None)
        return "ok"

    def _new_base(self, head: str) -> None:
        """The person may have merged the base into the branch: what came with it is not the item's work."""
        st = self.st
        at = gw.merge_base(self.project, head, self.base_ref())
        if at and at not in (head, st["base"]) and gw.is_ancestor(self.project, st["base"], at):
            st["base"] = at

    def _as_finalized(self, head: str) -> set[str]:
        """Files that the final commands wrote and nobody changed since. What was in them before had its review."""
        if not self.st["finalized"]:
            return set()
        later = gw.git(self.project, "diff", "--name-only", "--no-renames", "-z", self.st["finalized"], head).split("\0")
        return set(self.st["final_files"]) - set(later)

    def _part(self) -> int:
        return self.cfg["review"]["part_chars"]

    def set_level(self, kind: str, level: str, rule: str) -> None:
        """The highest of the rules and what a critic asked for, unless the person decided."""
        st = self.st
        raised = st["raised"].get(kind) or {}
        new = {"level": rv.highest(level, raised.get("level")), "rule": rule}
        if raised and new["level"] != level:
            new["rule"] = f"raised by {raised['by']}"
        if st["level_person"]:
            new = {"level": st["level_person"]["level"], "rule": f"set by the person: {st['level_person']['why']}"}
        if st["levels"].get(kind) != new:
            st["levels"][kind] = new
            self.e.decide(self, "review_level", of=kind, **new)

    def _records(self, kind: str) -> dict[str, dict]:
        """The records of the critics that count now: those of the level, and any with an open blocking finding."""
        level = self.st["levels"][kind]["level"]
        chosen = rv.choose(self.cfg["critics"], self.cfg["review"]["levels"][level])
        if chosen is None:
            raise Park("too_few_critics", f"the config has too few critics for level {level}")
        recs = self.st["reviews"][kind]
        names = [c["name"] for c in self.cfg["critics"] if c in chosen or rv.open_findings(recs.get(c["name"]) or {}, True)]
        return {n: recs.setdefault(n, {}) for n in names}

    def _review(self, kind: str, packet, facts: str, head: str) -> str:
        """Ask every critic of the level about every part it has not answered yet: ok, findings or error."""
        st, by_name, heard = self.st, {c["name"]: c for c in self.cfg["critics"]}, set()
        while True:
            recs = self._records(kind)
            packets = {n: packet(r) for n, r in recs.items()}
            for n, p in packets.items():
                if not p.parts and n not in heard and rv.open_findings(recs[n], True):
                    p.parts = ["(nothing changed since your last review; look at your open findings again)"]

            def one(name: str) -> None:
                self._ask_critic(by_name[name], kind, packets[name], recs[name], facts)

            self._together(one, [n for n, p in packets.items() if p.parts])
            if any(r.get("failed") for r in recs.values()):
                st["feedback"] = "\n".join(f"{n}: {r['failed']}" for n, r in recs.items() if r.get("failed"))
                for r in recs.values():
                    r.pop("failed", None)
                return "error"
            heard |= {n for n, p in packets.items() if p.parts}
            before = st["levels"][kind]["level"]
            for n, rec in recs.items():
                answers = list((rec.get("pending") or {}).values())
                if packets[n].parts:
                    rv.merge(rec, n, answers, by_name[n].get("blocking", ["high", "medium"]))
                rec.update(head=head, base=st["base"], covered=packets[n].digests, pending={}, errors={})
                for a in answers:
                    if a["raise_to"]:
                        self._asked_level(kind, n, a["raise_to"])
            self.e.save()
            if st["levels"][kind]["level"] == before:
                break
        recs = self._records(kind)
        if any(rv.open_findings(r, True) for r in recs.values()):
            st["feedback"] = self._findings(recs)
            return "findings"
        return "ok"

    def _asked_level(self, kind: str, critic: str, level: str) -> None:
        now = self.st["levels"][kind]["level"]
        higher = rv.LEVELS.index(level) > rv.LEVELS.index(now)
        if higher and not self.st["level_person"]:
            self.st["raised"][kind] = {"level": level, "by": critic}
            self.set_level(kind, level, f"raised by {critic}")
        else:
            self.e.decide(self, "level_request_ignored", of=kind, critic=critic, asked=level, level=now)

    def _ask_critic(self, critic: dict, kind: str, packet: rv.Packet, rec: dict, facts: str) -> None:
        with self.e.lock:
            pending, errors = rec.setdefault("pending", {}), rec.setdefault("errors", {})
        prompts = [ag.critic_prompt(critic, self.item, kind, packet, k, rv.open_findings(rec), facts) for k in range(len(packet.parts))]
        keys = [text_hash(p) for p in prompts]
        with self.e.lock:
            for key in set(pending) - set(keys):
                del pending[key]  # answers about an earlier version
        for k, (key, prompt) in enumerate(zip(keys, prompts), 1):
            while key not in pending:
                log = self.log(f"critic-{lc.safe_id(critic['name'])}-{kind}-{k}-{errors.get(key, 0) + 1}")
                argv, stdin = ag.tool_argv(critic, prompt, log)
                res, failure = self.ask(critic, argv, stdin, log.name, f"review_{kind}", critic.get("timeout", self.cfg["rounds"]["timeout_s"]))
                answer, problem = (None, failure.reason) if failure else rv.parse_answer(ag.answer_text(res))
                if answer and kind == "plan" and answer["score"] is None:
                    answer, problem = None, "the answer has no score"
                with self.e.lock:
                    if answer:
                        pending[key] = answer
                        rec.pop("failed", None)
                    else:
                        errors[key] = errors.get(key, 0) + 1
                        rec["failed"] = f"no usable answer about part {k}: {problem}"
                    self.e.save()
                if not answer and errors[key] >= self.cfg["review"]["max_errors"]:
                    return

    @staticmethod
    def _findings(recs: dict[str, dict], all_: bool = False) -> str:
        rows = []
        for rec in recs.values():
            for i, f in rv.open_findings(rec).items():
                tag = "must be fixed" if f["blocking"] or all_ else "optional"
                rows.append(f"- {i} [{f['severity']}, {tag}] {f['title']}" + "".join(
                    f"\n  {k}: {f[k]}" for k in ("where", "evidence", "fix") if f[k]))
        return "\n".join(rows)

    def _unread_answers(self) -> list[str]:
        return [a["id"] for a in self.e.inbox.pending_answers(self.item.id) if a["kind"] == "question"]

    def person_tasks(self) -> str:
        st, head = self.st, self.head()
        if head != st["checked"]:
            return "changed"
        answers = self._unread_answers()
        if answers and not st["finalized"]:
            st["feedback"] = f"The person answered {', '.join(answers)}. Change the work where it assumed something else; where it fits, change nothing."
            return "rejected"
        rejected, is_open = [], False
        texts = {t["id"]: t["text"] for t in self.marked() if t["person"]}
        for i, have in list(st["person"].items()):  # a number may name another task since the plan was corrected
            if have["status"] != "rejected" and have["text"] != texts.get(i):
                self.e.inbox.close(have["qid"], "the plan does not hold this task any more")
                del st["person"][i]
        for t in self.marked():
            if not t["person"]:
                continue
            have = st["person"].get(t["id"]) or {}
            if have.get("status") == "rejected":
                rejected.append(f"- The person looked at task {t['text']!r} and rejected it: {have['note']}")
                have["status"] = "again"
            elif have.get("status") == "closed":
                continue
            else:
                is_open = True
                if have.get("status") == "open" and have["commit"] != head:
                    self.e.inbox.close(have["qid"], "asked again for a newer commit")
                if have.get("status") != "open" or have["commit"] != head:
                    qid = self.e.inbox.add(
                        "person_task", self.item.id, st["step"],
                        f"Task {t['text']!r} of {self.item.id} is for you. Branch {st['branch']}, commit {head[:10]}, folder {self.wt}. "
                        f"Then `autoloop.py close {self.item.id} {t['id']} \"<note>\"` or `autoloop.py reject {self.item.id} {t['id']} \"<why>\"`")
                    st["person"][t["id"]] = {"status": "open", "qid": qid, "commit": head, "text": t["text"]}
        if rejected:
            st["feedback"] = "\n".join(rejected)
            return "rejected"
        if is_open:
            self.ensure()  # something to look at
            return "open"
        return "ok"

    # ----------------------------------------------------------------------- steps: finalize and integrate

    def refresh(self) -> str:
        """Bring the remote base up to date, and return its commit."""
        for cmd in cf.command_list(self.cfg["integrate"]["refresh"]):
            res = self.framework(cmd, "refresh", "integrate")
            if res["code"]:
                self._temporary(res)
                raise Park("refresh_failed", _output("integrate.refresh", res))
        sha = gw.resolve(self.project, self.base_ref())
        if sha is None:
            raise Park("refresh_failed", f"{self.base_ref()} does not exist")
        return sha

    def _temporary(self, res: dict) -> None:
        text = res["stdout"] + "\n" + res["stderr"]
        for p in self.cfg["integrate"]["wait_patterns"] or []:
            if re.search(p, text, re.I):
                raise Waiting([(f"integrate/{self.item.id}", fl.Failure(fl.WAIT, lc.tail(text.strip(), 300)))])

    def sync(self) -> str:
        st = self.st
        sha = self.already()
        if sha:
            st.update(base=gw.resolve(self.project, f"{sha}^2") or st["base"], checked=None)
            st["syncs"] += 1
            return "merged"
        if self.head() != st["checked"]:
            return "changed"
        self.ensure()
        base = self.refresh()
        self.e.waits.succeeded(f"integrate/{self.item.id}", None)
        if gw.is_ancestor(self.project, base, st["checked"]):
            return "unmoved"
        if st["syncs"] >= self.cfg["integrate"]["max_syncs"]:
            raise Park("base_keeps_moving", f"{self.base_ref()} moved again after {st['syncs']} merges; retry when it is quieter")
        self.clean_start()
        conflict = gw.merge_base_in(self.wt, base, self.step_id)
        if conflict:
            raise Park("conflict", f"merging {self.base_ref()} into {st['branch']} conflicts in: {', '.join(conflict)}. The branch is "
                       "unchanged; resolve it there, commit and retry")
        st.update(base=base, checked=None)
        st["syncs"] += 1
        return "merged"

    def finalize(self) -> str:
        st = self.st
        commands = cf.command_list(self.item.finalize_cmd)
        if st["finalized"]:
            return "ok" if self.head() == st["checked"] else "changed"
        st["tasks"] = [t.text for t in self.tasks().tasks]  # to notice later what the person added
        sha = self.already()
        if sha:
            return self._finalized(sha)
        if self.head() != st["checked"] or self._unread_answers():
            return "changed"
        marked = self.marked()
        if not commands and not marked and not any(v.get("at") == "finalize" for v in self.cfg["validators"]):
            return "ok"
        self.ensure()
        aside = self.ws.logs(self.item.id) / "strays"
        if (st["in_flight"] or {}).get("resumed"):
            gw.back_to_head(self.wt, aside, self.setup)  # everything of value was committed before this step
        self.clean_start()
        path = self.wt / self.item.tasks_file
        if marked:
            text = path.read_bytes().decode("utf-8")
            open_ = [t for t in pl.read_tasks(text, self.item.section).marked() if not t.done]
            path.write_bytes(pl.tick(text, open_).encode("utf-8"))
        own = [*(self.cfg["frameworks"].get(self.item.kind) or {}).get("finalize_paths", []), self.item.tasks_file]
        for n, cmd in enumerate(commands, 1):
            res = self.framework(cmd, f"finalize-{n}", "finalize")
            if res["code"]:
                self._undo_finalize(_output(f"finalize command {n}", res))
        c = self.look(own, builder=False)
        if c.outside or c.strays:
            self._undo_finalize("the final commands changed files outside finalize_paths: " + ", ".join(c.outside + c.strays))
        problem = self._validators("finalize")
        after = self.look(own, builder=False)
        if problem or after.outside:
            self._undo_finalize(problem or "a check for finalizing changed: " + ", ".join(after.outside))
        gw.move_aside(self.wt, after.strays, aside)
        st.update(final_files=after.commit, staged=gw.staged_tree(self.wt, after.commit))
        self.e.save()
        ok, out = gw.commit(self.wt, after.commit, self._message("finish"), self.step_id, self.log("commit"))
        if not ok:
            self._undo_finalize(f"the commit was refused:\n{lc.tail(out)}")
        return self._finalized(out)

    def _finalized(self, sha: str) -> str:
        """The plan may be archived now, so no builder can work on this item any more."""
        names = gw.git(self.project, "diff", "--name-only", "--no-renames", "-z", f"{sha}^", sha).split("\0") if sha else []
        sha = sha or self.head()  # the commands changed nothing, so the last commit is a builder's
        same = gw.tree(self.project, sha) == self.st["staged"]
        self.st.update(finalized=sha, checked=sha if same else None, final_files=[n for n in names if n and n in self.st["final_files"]])
        return "ok" if same else "changed"  # by a commit hook, after the checks

    def _set_aside(self, name: str) -> Path:
        """Back to the last commit, with everything that differs from it kept as a patch and as files."""
        patch = self.log(f"{name}.patch")
        patch.parent.mkdir(parents=True, exist_ok=True)
        gw.git(self.wt, "add", "-A", "--intent-to-add")
        patch.write_bytes(gw.git(self.wt, "diff", "--binary", "HEAD").encode("utf-8", "surrogateescape"))
        gw.back_to_head(self.wt, self.log(name), self.setup)
        return patch

    def _undo_finalize(self, message: str) -> None:
        patch = self._set_aside("result")
        raise Park("finalize_failed", f"{message}\nNothing was committed; what the commands made is in {patch}")

    def integrate(self) -> str:
        st, it = self.st, self.cfg["integrate"]
        self.ensure()
        base = self.refresh()
        if self._merged(base):
            return "merged"
        if self.head() != st["checked"]:
            return "changed"
        if not gw.is_ancestor(self.project, base, st["checked"]):
            return "base_moved"
        report = self.e.item_report(self)
        env = {"AUTOLOOP_TITLE": self.item.title, "AUTOLOOP_REPORT_FILE": str(report), "AUTOLOOP_HEAD": st["checked"],
               "AUTOLOOP_BASE_COMMIT": base}
        res = None
        for n, cmd in enumerate(cf.command_list(it["commands"]), 1):
            res = self.framework(cmd, f"integrate-{n}", "integrate", it["timeout_s"], env)
            if res["code"]:
                break
        if self._merged(self.refresh(), base):  # whatever the commands say
            return "merged"
        if res["code"]:
            self._temporary(res)
            raise Park("integrate_failed", _output("integrate", res))
        raise Park("integrate_failed", f"the commands succeeded, but {self.base_ref()} does not hold the change:\n"
                   + lc.tail(res["stdout"] + res["stderr"]))

    def _merged(self, base: str, expected: str | None = None) -> bool:
        state, at = gw.merge_state(self.project, self.st["base"], self.head(), base)
        if state == gw.UNSURE:
            raise Park("merge_undone", f"{self.st['branch']} was merged in {at[:10]}, but {self.base_ref()} no longer holds all of it. "
                       f"Say `autoloop.py integrated {self.item.id}` when that is right, or repair the base and retry")
        if state != gw.MERGED:
            return False
        if expected and gw.tree(self.project, at) != gw.tree(self.project, self.head()):
            self.e.inbox.add("note", self.item.id, "integrate", f"{self.item.id} was merged in {at[:10]}, while the checks ran on "
                             f"{self.head()[:10]}: the base moved meanwhile, so the merged result itself was not checked")
        self.st["merged"] = at
        return True

    # ----------------------------------------------------------------------- failed work

    def fail(self, feedback: str) -> str:
        self.st["feedback"] = feedback
        return "failed"


def plan_hash(docs: dict[str, str]) -> str:
    """The plan apart from ticks and line ends: what an approval is about."""
    return text_hash(json.dumps({p: pl.unticked(t) for p, t in sorted(docs.items())}))


def _output(name: str, res: dict) -> str:
    text = lc.tail((res["stdout"] + "\n" + res["stderr"]).strip(), OUTPUT_CHARS)
    return f"Failed: {name} (exit {res['code']})\n```\n{text}\n```"
