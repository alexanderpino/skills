# Extend (Day-2) and fallback escalation

Two ways the architect re-enters a running project: a human asks for a new feature (**extend**), or
engine-builder struck out three times on a milestone (**escalate**). Both change the contract only
through `scripts/architect_ctl.py`, both write an ADR, both end by handing back to engine-builder.

## 1. Extend: new feature on an existing contract

Entry: `.engine/profile.json` exists and the request adds capability ("add rollback netcode", "add a VR
mode", "we need terrain streaming").

1. **Refresh discovery.** `discover-host --root .` and `discover-providers --root .` (the host and the
   provider set may have changed since `init`).
2. **Catalog lookup, not research.** Find the module(s) for the feature in
   `assets/catalog/engine-reference-architecture.json` and evaluate their include rules against the
   current profile axes (`references/reference-architecture.md`). Research only an entry whose
   verification date is stale or marked volatile. No catalog module fits ⇒ the feature is outside the
   reference architecture: switch to `co_architect` (`references/co-architect-protocol.md`).
3. **Axis check.** Does the feature move a profile axis?

   | feature | axis change | consequence |
   | --- | --- | --- |
   | online multiplayer (rollback, lockstep) | determinism → `lockstep_cross_platform` | `replay` gate on every sim milestone; Jolt cross-platform flag ADR |
   | VR mode | `xr_mode`, `xr_targets`, `target_fps` → 90, budget → 11.11 ms | `xr_stereo` gate; renderer ladder re-checked against the new budget |
   | world > 10 km | `world_scale` → `large_world_64bit` | a milestone must require `world-ecs-and-lwc` |
   | new platform | `target_platforms` | platform matrix rows in every affected ADR |

   `extend` adds milestones only; it does not edit profile axes. An axis change is a profile change:
   write the superseding ADR first, then edit `.engine/profile.json` (architect-owned) and run
   `validate`. Re-run `infer` with the original prompt plus the feature to see the new scope verdict;
   anything below `proceed` stops the extend and opens a co-architect conversation.
4. **Milestones + ADR.**
   `extend --root . --feature "<feature>" --blueprints a,b --capabilities x,y --gates g1,g2`.
   - Blueprints: from `--blueprints`, else from domain words in the feature text; neither ⇒ exit 2.
   - Gates: from `--gates`, else derived (base gates, plus `replay` for sim blueprints when determinism
     ≠ `none`, `visual`, `gpu_validation`, `tsan`, `xr_stereo`, `asset_lint`, `ratchet` in brown-field as
     the blueprints require). Never pass fewer than the profile requires.
   - Placement: `M_FINAL` not done ⇒ the new milestone goes **before** it and `M_FINAL` gains it in
     `depends_on`, its gates and its capabilities. `M_FINAL` done ⇒ the new milestone goes **after** it
     and depends on the previous last milestone (Day-2 milestones follow a done `M_FINAL`; `validate`
     accepts that order only then).
   - Without a host change process, `extend` writes the ADR "Extend: <feature>" itself (fallback = the
     blueprint's ladder, `references/decision-matrices-and-fallbacks.md`). If the feature replaces an
     earlier decision or moves an axis, also write `new-adr --root . --title T --supersedes ADR-NNNN`.
     Host architecture review applies (`references/host-framework-cooperation.md` §8).
5. **Proposal when the host has a change process.** With `policies.change_process.kind ==
   proposal_dir`, `extend` adds the milestone with status `blocked`, writes
   `.engine/proposals/<slug>.json` + `.md` and no ADR. Mirror the proposal into the host's proposal
   directory through the host's own process; after approval, `extend --root . --approve <slug>`
   unblocks the milestone (`pending`) and writes the ADR.
6. `validate --root .` exits 0; the CLI already appended to `.engine/progress.md`; add the host
   checkpoint line if any; **hand off: invoke engine-builder.** The architect does not implement M1+.

## 2. Fallback escalation mode

Entry: milestone status `escalated` and `.engine/escalations/<ID>.json` present (engine-builder's
`record-fail` wrote it at strike 3 and exited 3).

1. **Read the escalation.** The three failure reasons, the failing gates, the attempt stashes
   (`git stash list` entries `engine-builder <ID> attempt n`). Inspect stashes with
   `git stash show -p stash@{n}`; never pop them into the working tree.
2. **Classify.**

   | failure looks like | action |
   | --- | --- |
   | the subsystem is too hard or too slow for this milestone (perf gate, desync, crash in the new code) | step the blueprint's ladder (step 3) |
   | the host cannot run a gate (no lavapipe, no ASAN) | re-probe; if really absent, step the `verification-profiling-and-ci` ladder, which records a debt ADR |
   | the milestone is mis-specified (wrong deliverable, impossible acceptance) | new or split milestone through `extend` plus an ADR; do not step a ladder |
   | the gate threshold "feels" strict | not a reason: thresholds come from the profile; never loosen one to pass |

3. **Step exactly one rung.** `escalate --root . --milestone ID`:
   - steps the ladder of the milestone's **first** `required_blueprints` entry (2D profiles use the 2D
     ladder where one exists). The current rung is where the design sits now, not the length of
     `fallback_history`: for a blueprint with a profile subsystem it is the rung of
     `profile.subsystems.<x>.choice` (tier1/tier2 designs can start below rung 0, e.g. SDL_GPU on rung 1
     of the HAL ladder, so the first escalation goes to rung 2 and the second is exhausted); for ladders
     without one (rendering, core, jobs, verification) it is the design's start rung, moved to the index
     of the last `fallback_history[].to`,
   - writes the superseding ADR (old choice → next rung, Context = the escalation's reason) and marks
     the superseded ADR's Status line (`Superseded by ADR-NNNN`), the one exception to append-only (§4),
   - updates `profile.subsystems.<x>` (`choice` = new rung, `adr`, `fallback` = the rung after it),
   - appends `{adr, from, to, utc}` to `fallback_history`, sets `fallback_option` to the next rung,
     resets `attempts` to 0 and status to `pending`,
   - moves the escalation file to `.engine/escalations/consumed/`.
   If the failures cite a blueprint other than the first one, the CLI would step the wrong ladder: treat
   that as a mis-specified milestone (split it through `extend`) instead of escalating.
4. **Re-validate and hand back.** `validate --root .` exits 0, progress line written, host checkpoint
   line written; invoke engine-builder, which restarts the milestone from a clean `base_commit`.

## 3. Exhausted ladder ⇒ blocked

When the blueprint already sits on its last rung (or the milestone has no blueprint), `escalate` sets the
milestone `blocked`, consumes the escalation file and exits 3. Then:

1. Switch to `co_architect` with the human. Present the evidence (three reasons, failing gate output,
   rung history from `fallback_history`) and these options:
   - cut the feature from the slice (milestone `superseded`, slice acceptance edited by ADR),
   - change the slice so the requirement is reachable (new milestone through `extend`),
   - accept a debt ADR with an owner and an expiry (only for verification rungs; review rule: no
     `M_FINAL` acceptance while it is open).
2. Record the human's choice as an ADR before touching milestones.
3. Apply it, `validate`, hand back to engine-builder.

Autonomous mode cannot resolve a blocked milestone. It stops and reports; it never invents a fourth rung.

## 4. Invariants

- One escalation = one blueprint = one rung = one superseding ADR.
- ADRs are append-only: supersede, never edit. Sole exception: the CLI's `--supersedes` rewrites the old
  ADR's Status line; its Context, Decision and Consequences never change.
- engine-builder changes only `status`, `attempts`, `base_commit` and `evidence` through its own CLI;
  `fallback_history` is appended by `escalate`; everything else in `.engine/milestones.json` changes only
  through `architect_ctl.py`.
- `M0` stays first; `M_FINAL` depends transitively on every milestone before it, and only Day-2
  milestones that depend on a done `M_FINAL` may follow it.
