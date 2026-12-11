# Co-architect protocol

Co-architect mode is a design conversation with a human, ending in an accepted `.engine/profile.json`.
Enter it when the user asks to design, review or sanity-check; when `infer`'s first rationale line says
no genre keyword matched;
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
| (tier3 or `mmo_online_world`) and team < 30 | `reduce_scope` |
| otherwise | `proceed` |

`infer` detects the triple by "nanite", "virtual geometry", "virtualized geometry", "cluster lod",
"restir", "server meshing", and only that triple: `rationale` is written by the CLI and holds no other
red flag. The architect detects the rest of this table by reading the prompt and records each one, whatever
the verdict, in the honest recommendation (§5) and in an ADR (Context: the flag; Decision: the default
answer below or the human's override).

| red flag | why it is flagged | default answer |
| --- | --- | --- |
| virtual geometry (cluster-DAG LOD, "Nanite-like") | cluster build, streaming, software raster path and GPU-driven culling all at once | tier3 only, capability-gated; otherwise meshoptimizer LODs + GPU culling |
| ReSTIR GI / DI | needs hardware RT, temporal reuse, denoiser; worst fallback story | baked or probe GI; ReSTIR only as an optional tier3 path |
| server meshing | distributed authority, entity hand-off, ops cost | single authoritative server per zone + interest management |
| custom editor at tier1 | an editor is a product of its own | data files + hot reload (bottom rung of the editor ladder) |
| motion matching, virtual shadow maps, cross-platform 3D physics determinism | tier3 cost, narrow benefit outside its genre | blend trees, cascaded shadows, same-binary replay |

## 4. Use-an-existing-engine criteria (concrete)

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
2. Stage 1: `init --root . --prompt "<request>" --mode co_architect [--team-size N] [--months N]`
   writes `.engine/profile.json` (with `scope_assessment`: verdict, team, months, every rationale line
   including assumptions and the red-flag triple if detected) and stops. No ADRs, no milestones, no skeleton.
3. Put the gate questions and the recommendation (§5) to the human.
4. Stage 2, only after acceptance: re-run `init --mode co_architect` with the confirmed flags
   (`--prompt` with the accepted scope, `--team-size`, `--months`, `--genre`, `--platforms`). While
   `.engine/milestones.json` is absent no `--force` is needed; this writes ADRs, milestones and the M0
   skeleton. Option C also gets an ADR "Proceed against scope assessment" (`new-adr --status Accepted`)
   listing the accepted risks; the computed verdict stays as it was.
5. Option B (existing engine): stop after stage 1. The profile records why; nothing is scaffolded.
   An autonomous `init` that meets a verdict ≠ `proceed` exits 3 with the rationale and writes nothing:
   that is the hand-off into this protocol (`--accept-scope-risk` exists for an already-accepted option C).
6. A blocked milestone (ladder exhausted) ends with a human choice recorded as an ADR: cut the feature,
   change the slice, or accept a debt ADR (`references/extend-and-escalation.md` §3).

## 7. Worked example: solo MMO

Request: "I'm solo, 6 months. MMO with Nanite-style virtual geometry, ReSTIR GI and server meshing."

`infer` (real output): genre `mmo_online_world`, tier3, `large_world_64bit`, 20 Hz server-auth with
interest management; verdict `use_existing_engine`; rationale "MMO scope with a team of 1 (< 10)" and
"requested advanced features detected: restir, server_meshing, virtual_geometry". Team-months =
1 × 6 = 6, so rule 2 (all three, 6 < 120) holds as well.

Pushback, verbatim:

```
Verdict: use_existing_engine
Arithmetic: 1 × 6 = 6 team-months; tier 3; red flags: virtual geometry, ReSTIR GI, server meshing
What breaks first: server meshing. Distributed entity authority is a distributed-systems project of
  its own, and it is the one feature with no single-server fallback inside the same design.
Options:
  A. Reduce scope: online isometric action-RPG, one authoritative server, up to 8 players per session,
     meshoptimizer LODs + GPU culling, baked/probe GI. Genre 2_5d_isometric_arpg, tier 2, fp32 world.
  B. Use an existing engine that already ships virtual geometry and dynamic GI; spend the 6 months on
     the game and a single-server backend.
  C. Proceed as asked: recorded as accepted risk. Expect the HAL and renderer milestones to use up
     the timeline before any networking milestone starts.
Recommendation: B, because 6 team-months does not cover any one of the three red flags, and the game
  is not differentiated by them.
```

If the human picks A, re-run `infer` with the reduced prompt and `--team-size 1 --months 6` and show the
new verdict (`proceed`: tier2, not mmo, no red-flag triple). If keyword scoring still lands on a tier3
genre, pass `--genre 2_5d_isometric_arpg` to `init`; only then scaffold.
