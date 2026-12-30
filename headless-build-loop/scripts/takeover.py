"""Take over a plan that the person corrected in the checkout while its item was parked."""
from __future__ import annotations

import gitwork as gw
import loopcore as lc
import plans as pl
from work import Park, Work, plan_hash


def take_over(work: Work) -> None:
    """Commit the checkout's plan on the item's branch when it changed since, and ask for approval again."""
    st, project = work.st, work.project
    if not st["branch"] or not st["plan_from"] or st["finalized"]:
        return
    found = pl.find(project, work.cfg, work.item)
    if not found:
        return
    old, work.item = work.item, found
    theirs = work.docs(gw.resolve(project, "HEAD"))
    work.item = old
    seen, st["two_plans"] = st["two_plans"], None
    if plan_hash(theirs) == st["plan_from"]:
        return
    # A list of tasks that both sides made counts too; one that only the branch has was written by `prepare`.
    known = {p for p in work.docs(st["start"]) if p != old.tasks_file or p in theirs} | ({old.tasks_file} & set(theirs))
    ours = {p: t for p, t in work.docs().items() if p in known}
    both = {"theirs": plan_hash(theirs), "ours": plan_hash(ours)}
    if both["ours"] == both["theirs"] or (seen and seen["theirs"] == both["theirs"] and seen["ours"] != both["ours"]):
        # The same on both sides, or the person brought the two together on the branch since they were told.
        work.ensure()
        work.reread()
        st.update(plan_from=both["theirs"], step=_first_step(work), checked=None, mode="build")
        return
    if both["ours"] != st["plan_from"]:
        st["two_plans"] = both
        raise Park("two_plans", f"the plan was changed on {st['branch']} and in your checkout ({gw.resolve(project, 'HEAD')[:10]}). "
                   "Bring them together on the branch and commit that, or undo yours in the checkout; then retry")
    work.ensure()
    gone = [p for p in known if p not in theirs]
    for path, text in theirs.items():
        now = gw.file_at(project, work.head(), path)
        target = work.wt / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((pl.keep_ticks(text, now) if path == found.tasks_file and now else text).encode("utf-8", "surrogateescape"))
    for path in gone:
        (work.wt / path).unlink(missing_ok=True)
    ok, out = gw.commit(work.wt, [*theirs, *gone], work._message("corrected plan"), work.step_id + "-plan", work.log("commit"))
    if not ok:
        raise Park("plan_problem", f"the corrected plan could not be committed: {lc.tail(out)}")
    work.reread()
    st.update(plan_from=plan_hash(theirs), step=_first_step(work), approval=None, feedback="", cause="", checked=None, mode="build")


def _first_step(work: Work) -> str:
    """Where an item with a corrected plan goes on: a list of tasks may still have to be written."""
    return "prepare" if work.item.tasks_file and work.item.tasks_file not in work.docs() else "approve_plan"
