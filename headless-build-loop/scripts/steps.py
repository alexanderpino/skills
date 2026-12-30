"""The order of an item's steps, as one pure function, so that tests cover every case.

    workspace -> [prepare] -> approve_plan -> (build -> check -> commit) per task group
    -> final_checks -> loop_tasks -> review -> person_tasks -> [sync] -> finalize -> [integrate]

`fix` -> check -> commit repairs a finished item and returns to final_checks.
"""
from __future__ import annotations

from dataclasses import dataclass

DONE = "done"
PARK = "park"

STEPS = ("workspace", "prepare", "approve_plan", "revise", "build", "fix", "check", "commit",
         "final_checks", "loop_tasks", "review", "person_tasks", "sync", "finalize", "integrate")
# A finished step of these leaves a commit with a trailer; a restart looks for that first.
COMMITTING = {"prepare", "revise", "commit", "sync", "finalize"}


@dataclass(frozen=True)
class Facts:
    """What the table needs to know about an item, taken after the step has ended."""
    needs_prepare: bool = False
    has_open_group: bool = False
    fixing: bool = False            # check and commit belong to a fix, not to a group's build
    prepares_left: bool = True
    revises_left: bool = True
    rounds_left: bool = True        # in the current group
    fixes_left: bool = True
    review_errors_left: bool = True
    syncs_left: bool = True
    stalled: bool = False
    integrates: bool = False        # the project configured `integrate`
    finalized: bool = False         # the plan may be archived, so a builder can no longer fix anything


def after(step: str, outcome: str, f: Facts) -> tuple[str, str | None]:
    """(next step, reason). The next step is DONE, or PARK with the reason for the person."""
    if step == "workspace":
        if outcome != "ok":
            return PARK, "workspace_failed"
        return ("prepare" if f.needs_prepare else "approve_plan"), None
    if step == "prepare":
        if outcome == "ok":
            return "approve_plan", None
        return ("prepare", None) if f.prepares_left else (PARK, "prepare_failed")
    if step == "approve_plan":
        if outcome == "approved":
            return ("build" if f.has_open_group else "final_checks"), None
        if outcome == "ask":
            return PARK, "approval"
        if outcome == "error":
            return ("approve_plan", None) if f.review_errors_left else (PARK, "critic_errors")
        if outcome == "rejected":            # by the person, who may do so as often as they like
            return "revise", None
        return ("revise", None) if f.revises_left else (PARK, "plan_not_approved")
    if step == "revise":
        return ("approve_plan", None) if outcome == "ok" else (PARK, "revise_failed")
    if step in ("build", "fix"):
        return ("check", None) if outcome == "ok" else _again(f)
    if step == "check":
        return ("commit", None) if outcome == "ok" else _again(f)
    if step == "commit":
        if outcome != "ok":
            return _again(f)
        return ("build" if f.has_open_group and not f.fixing else "final_checks"), None
    if step == "final_checks":
        return ("loop_tasks", None) if outcome == "ok" else _fix(f)
    if step == "loop_tasks":
        return ("review", None) if outcome == "ok" else _fix(f)
    if step == "review":
        if outcome == "ok":
            return "person_tasks", None
        if outcome == "error":
            return ("review", None) if f.review_errors_left else (PARK, "critic_errors")
        return _fix(f)
    if step == "person_tasks":
        if outcome == "open":
            return PARK, "person_task"
        if outcome == "rejected":
            return (PARK, "failed_after_finalize") if f.finalized else ("fix", None)
        return ("sync" if f.integrates else "finalize"), None
    if outcome == "changed" and step in ("sync", "finalize", "integrate"):
        return "final_checks", None          # the branch is not at the commit that was checked
    if step == "sync":
        if outcome == "unmoved":
            return "finalize", None
        if outcome == "merged":
            return ("final_checks", None) if f.syncs_left else (PARK, "base_keeps_moving")
        return PARK, "conflict"
    if step == "finalize":
        if outcome != "ok":
            return PARK, "finalize_failed"
        return ("integrate" if f.integrates else DONE), None
    if step == "integrate":
        if outcome == "merged":
            return DONE, None
        if outcome == "base_moved":
            return "sync", None
        return PARK, "integrate_failed"
    raise ValueError(f"unknown step {step!r}")


def _again(f: Facts) -> tuple[str, str | None]:
    if f.fixing:
        return _fix(f)
    if f.stalled:
        return PARK, "stalled"
    return ("build", None) if f.rounds_left else (PARK, "max_rounds")


def _fix(f: Facts) -> tuple[str, str | None]:
    if f.finalized:
        return PARK, "failed_after_finalize"
    if f.stalled:
        return PARK, "stalled"
    return ("fix", None) if f.fixes_left else (PARK, "max_fixes")
