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

   An axis change recomputes the scope verdict (`references/genre-inference-matrix.md` §5). A verdict
   that drops below `proceed` stops the extend and opens a co-architect conversation.
4. **ADR.** `new-adr --root . --title "<feature>" --decision "<decision>" --fallback "<next rung>"`
   (ladders in `references/decision-matrices-and-fallbacks.md`). If the feature replaces an earlier
   decision, add `--supersedes ADR-NNNN`. Host architecture review applies
   (`references/host-framework-cooperation.md` §8).
5. **Milestones.**
   `extend --root . --feature "<feature>" --blueprints a,b --capabilities x,y --gates g1,g2`.
   - New milestones are inserted **before `M_FINAL`**, which stays last and gains them in `depends_on`.
   - `M_FINAL` not yet done: nothing else changes.
   - `M_FINAL` already done: it returns to `pending`, because the slice must be re-verified with the
     feature in it. Its old evidence stays in git history.
   - Gates: the blueprint defaults plus whatever the axis check added; never fewer than the profile
     requires.
6. **Proposal when the host has a change process.** With `policies.change_process.kind ==
   proposal_dir`, step 5 drafts into `.engine/proposals/<slug>` plus a host proposal; apply with
   `extend --root . --approve <slug>` after approval. Without one, step 5 applies directly.
7. `validate --root .` exits 0; append to `.engine/progress.md` (and the host checkpoint, if any);
   **hand off: invoke engine-builder.** The architect does not implement M1+ milestones.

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
   | the milestone is mis-specified (wrong deliverable, impossible acceptance) | fix the milestone through `extend`-style ADR; do not step a ladder |
   | the gate threshold "feels" strict | not a reason: thresholds come from the profile; never loosen one to pass |

3. **Step exactly one rung.** `escalate --root . --milestone ID`:
   - picks the ladder of the failing blueprint (the milestone's blueprint the failures cite; ambiguous ⇒
     the first in `required_blueprints` whose module paths appear in the failures),
   - writes the superseding ADR (old choice → next rung, Context = the three failure reasons),
   - updates `profile.subsystems.<x>` (`choice` = new rung, `fallback` = the rung after it),
   - appends `{adr, from, to, utc}` to the milestone's `fallback_history`,
   - resets `attempts` to 0 and status to `pending`, and consumes the escalation file.
4. **Re-validate and hand back.** `validate --root .` exits 0, progress line written, host checkpoint
   line written; invoke engine-builder, which restarts the milestone from a clean `base_commit`.

## 3. Exhausted ladder ⇒ blocked

When the blueprint already sits on its last rung, `escalate` sets the milestone `blocked` and exits
non-zero. Then:

1. Switch to `co_architect` with the human. Present the evidence (three reasons, failing gate output,
   rung history from `fallback_history`) and these options:
   - cut the feature from the slice (milestone `superseded`, slice acceptance edited by ADR),
   - change the slice so the requirement is reachable (new milestone through `extend`),
   - accept a debt ADR with an owner and an expiry (only for verification rungs; `M_FINAL` cannot pass
     while it is open).
2. Record the human's choice as an ADR before touching milestones.
3. Apply it, `validate`, hand back to engine-builder.

Autonomous mode cannot resolve a blocked milestone. It stops and reports; it never invents a fourth rung.

## 4. Invariants

- One escalation = one blueprint = one rung = one superseding ADR.
- ADRs are append-only: supersede, never edit.
- engine-builder changes only `status`, `attempts`, `base_commit` and `evidence` through its own CLI;
  `fallback_history` is appended by `escalate`; everything else in `.engine/milestones.json` changes only
  through `architect_ctl.py`.
- `M0` stays first and `M_FINAL` last, depending transitively on every other milestone.
