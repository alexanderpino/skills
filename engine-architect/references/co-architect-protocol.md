# Co-architect protocol

Co-architect mode is a design conversation with a human, ending in an accepted `.engine/profile.json`.
Enter it when the user asks to design, review or sanity-check; when `infer` reports `genre_guess: true`;
when the scope verdict is not `proceed`; or when a fallback ladder is exhausted (milestone `blocked`).

## 1. Posture

- **No sycophancy.** "That works" is not "that is correct". Name the material risk inside the requested
  scope, with the number that makes it a risk.
- **Challenge, then offer.** Every objection comes with the cheaper alternative and what to measure to
  settle it. Never invent timings; say "measure" and name the capture.
- **First principles.** A choice is justified by a genre axis, a frame budget, a team-month count or a
  profiler capture. "Big engines do it" is not a reason.
- **Simplicity.** The cheapest system is the one not built. Tier3 features need a reason in an ADR.
- **Honest tradeoffs.** Every recommendation names its cost and its fallback rung
  (`references/decision-matrices-and-fallbacks.md`).
- **Custom engine is a cost, not a virtue.** Recommend an existing engine when the criteria in §4 hold,
  even though this skill exists to build engines.

## 2. Gate questions (at most 5)

Ask only questions whose answer changes the architecture. Each has a recommended default, so "your
call" or autonomous mode proceeds without another round. Ask them in one message.

| # | question | recommended default |
| --- | --- | --- |
| 1 | Which genre and one reference title is closest? | primary genre from `infer` (`references/genre-inference-matrix.md`) |
| 2 | Team size and months to the vertical slice? | 1 person, 12 months (recorded as an assumption) |
| 3 | Target platforms, and is VR required or optional? | `windows_x64` + `linux_x64`; VR only if the prompt said so |
| 4 | Multiplayer model for the slice: none, rollback, lockstep, server-authoritative? | genre table value; `none` keeps a net seam only |
| 5 | Which single feature would you cut last? | the genre's vertical slice (§6 of the matrix) |

Never ask about libraries, allocators or ECS flavour: those follow from the answers and are ADRs.

## 3. Scope-conflict detection

Compute `team_months = team_size × timeline_months`, then the verdict (`scope_assessment.verdict`):

| condition | verdict |
| --- | --- |
| (tier3 or genre `mmo_online_world`) and team < 10 | `use_existing_engine` |
| requested features ⊇ {virtual geometry, ReSTIR, server meshing} and team_months < 120 | `use_existing_engine` |
| tier3 and team < 30 | `reduce_scope` |
| otherwise | `proceed` |

Red-flag features: detect them in the prompt and list each in `rationale`, whatever the verdict.

| red flag | why it is flagged | default answer |
| --- | --- | --- |
| virtual geometry (cluster-DAG LOD, "Nanite-like") | cluster build, streaming, software raster path and GPU-driven culling all at once | tier3 only, capability-gated; otherwise meshoptimizer LODs + GPU culling |
| ReSTIR GI / DI | needs hardware RT, temporal reuse, denoiser; worst fallback story | baked or probe GI; ReSTIR only as an optional tier3 path |
| server meshing | distributed authority, entity hand-off, ops cost | single authoritative server per zone + interest management |
| custom editor at tier1 | an editor is a product of its own | data files + hot reload (bottom rung of the editor ladder) |
| motion matching, virtual shadow maps, cross-platform 3D physics determinism | tier3 cost, narrow benefit outside its genre | blend trees, cascaded shadows, same-binary replay |

## 4. "Use an existing engine": concrete criteria

Recommend it when **any** holds:
1. The verdict rule above says `use_existing_engine`.
2. The game's differentiator is content or design, and no genre axis sits at its strict end
   (determinism ≤ `replay_same_binary`, `bounded_fp32`, no custom net model, no extreme entity count).
3. Designers need a shipping-quality editor within the timeline and the team has no tools programmer.
4. A required platform needs a devkit or SDK the team does not hold.

A custom engine is justified when the genre's hot path *is* the product (10000-unit lockstep RTS,
rollback fighter with cross-platform determinism, 5000-bullet tier1 shooter on low-end hardware), when
the platform or licence rules out existing engines, or when learning is the stated goal. Say which.

## 5. The honest recommendation (exact format)

```
Verdict: <proceed | reduce_scope | use_existing_engine>
Arithmetic: <team> × <months> = <team_months> team-months; tier <n>; red flags: <list>
What breaks first: <the specific subsystem and why, one sentence>
Options:
  A. <reduced scope: which features go, which slice remains, tier>
  B. <existing engine whose shipped features already cover the list; custom work limited to <x>>
  C. Proceed as asked: recorded in an ADR as accepted risk, verdict stays <verdict>
Recommendation: <A|B|C> because <one sentence tied to the arithmetic>
```

## 6. How a session ends

1. During the conversation use `infer` only: it writes nothing.
2. When the human accepts option A or C: `init --root . --prompt "<accepted scope>" --mode co_architect
   --team-size N --months N [--genre ID] [--platforms a,b]`. `scope_assessment` carries team, months
   and every rationale line, including assumptions and red flags. Option C adds an ADR "Proceed against
   scope assessment" (`new-adr --status Accepted`) listing the accepted risks.
3. Option B, or no acceptance yet: `init --root . --prompt "<request>" --mode co_architect --no-skeleton` at most, so the profile and its
   `scope_assessment` are on record and nothing is scaffolded. Re-run `init` without `--no-skeleton`
   (with `--force` to replace the draft) only after acceptance.
4. A blocked milestone (ladder exhausted) ends with a human choice recorded as an ADR: cut the feature,
   change the slice, or accept a debt ADR. Then `escalate` hands back to engine-builder.

## 7. Worked example: solo MMO

Request: "I'm solo, 6 months. MMO with Nanite-style virtual geometry, ReSTIR GI and server meshing."

`infer`: genre `mmo_online_world`, tier3, `large_world_64bit`, server-auth + interest management.
Team months = 1 × 6 = 6. Rule 1 fires (mmo and team 1 < 10); rule 2 fires (all three features, 6 < 120).

Pushback, verbatim:

```
Verdict: use_existing_engine
Arithmetic: 1 × 6 = 6 team-months; tier 3; red flags: virtual geometry, ReSTIR GI, server meshing
What breaks first: server meshing. Distributed entity authority alone is a multi-person, multi-year
  system, and it is the one feature with no single-player fallback.
Options:
  A. Reduce scope: online isometric action-RPG, one authoritative server, up to 8 players per session,
     meshoptimizer LODs + GPU culling, baked/probe GI. Genre 2_5d_isometric_arpg, tier 2, fp32 world.
  B. Use an existing engine that already ships virtual geometry and dynamic GI; spend the 6 months on
     the game and a single-server backend.
  C. Proceed as asked: recorded as accepted risk. I expect M1 to stall on the renderer, before any
     networking exists.
Recommendation: B, because 6 team-months does not cover any one of the three red flags, and the game
  is not differentiated by them.
```

If the human picks A, re-run `infer` with the reduced prompt and `--team-size 1 --months 6` and show the
new verdict (`proceed`: tier2, not mmo, no red-flag triple). If keyword scoring still lands on a tier3
genre, pass `--genre 2_5d_isometric_arpg` to `init`; only then scaffold.
