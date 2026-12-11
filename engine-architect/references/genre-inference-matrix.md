# Genre inference matrix

Turns a one-line request into `.engine/profile.json` axes, budgets and a vertical slice with numeric
acceptance. `python3 scripts/architect_ctl.py infer --prompt "<request>" [--team-size N] [--months N]` encodes
these rules and prints the result without writing anything; read its output against this file before
`init`. Inference **evaluates the catalog axes and include rules** in
`assets/catalog/engine-reference-architecture.json` (see `references/reference-architecture.md`); it is
not a research step.

## 1. Genre table (data encoded in `architect_ctl.py`)

| genre id | keywords (any) | dim | tier | tick Hz | fps | determinism | world_scale | xr | net | key blueprints beyond core |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `2d_platformer` | platformer, metroidvania, pixel | 2d | 1 | 60 | 60 | replay_same_binary | fp32 | none | none | rendering, physics (Box2D), animation, audio, ui |
| `2d_bullet_hell_roguelike` | bullet hell, shmup, roguelike, roguelite, twin-stick | 2d | 1 | 60 | 60 | replay_same_binary | fp32 | none | none | rendering (sprite batch), math (grid broadphase), audio, ui |
| `2d_rollback_fighter` | fighting, fighter, rollback, ggpo | 2d | 1 | 60 | 60 | lockstep_cross_platform | fp32 | none | rollback P2P | input (buffering), networking, math (fixed-point/strict FP), animation |
| `2_5d_isometric_arpg` | isometric, arpg, action-rpg, diablo-like, 2.5d | 2_5d | 2 | 30 | 60 | replay_same_binary | fp32 | none | optional | rendering, navigation, animation, assets |
| `3d_rts_mass_units` | rts, real-time strategy, units, 10,000 | 3d | 2 | 30 | 60 | lockstep_cross_platform | fp32 | none | lockstep | jobs, ecs, navigation (flow+ORCA), frame-graph, networking |
| `3d_competitive_shooter` | shooter, fps, arena, tactical shooter | 3d | 2 | 64 | 144 | replay_same_binary | fp32 | none | server-auth + prediction + lag comp | networking, physics, input, frame-graph |
| `3d_open_world_rpg` | open world, open-world, aaa, rpg | 3d | 3 | 30 | 60 | none | **64-bit** | none | none (seam) | everything incl. frame-graph, LWC streaming, editor |
| `3d_action_adventure` | third-person, action-adventure, souls | 3d | 2 | 60 | 60 | replay_same_binary | fp32 | none | none | rendering, animation, physics |
| `vr_physics_action` | vr, openxr, quest, pcvr, 6dof | 3d | 2 | 90 | 90 | replay_same_binary | fp32 | standalone/pcvr/hybrid | none | input-haptics-and-xr, physics (Jolt), rendering (Forward+ MSAA multiview) |
| `racing_sim` | racing, driving, kart | 3d | 2 | 120 | 60 | replay_same_binary | fp32 (64 if > 10 km) | none | optional | physics, input (FFB), audio |
| `mmo_online_world` | mmo, mmorpg, server meshing, persistent world | 3d | 3 | 20 | 60 | none | 64-bit | none | server-auth + interest mgmt | co-architect pushback unless team ≥ 30 |
| `puzzle_casual` | puzzle, casual, match-3, card | 2d | 1 | 60 | 60 | replay_same_binary | fp32 | none | none | rendering, ui, audio |

`fp32` = `bounded_fp32`, `64-bit` = `large_world_64bit`. Tier n = `tier1_indie | tier2_aa | tier3_aaa`.

## 2. Keyword rules

1. Lower-case the prompt; match keywords on word boundaries; multi-word keywords match as phrases.
2. `fps` counts as a shooter keyword only when it is not preceded by a number: "60 fps" is a frame-rate
   request (`target_fps = 60`), "an fps" is a genre. Same for `N hz` → `sim_tick_hz` override.
3. Score = keyword hits per genre. Highest score is the **primary** genre (ties: higher tier, then table
   order). `--genre ID` on `init`/`adopt` overrides scoring.
4. Every other genre with ≥ 1 hit is **secondary**: it contributes axes per §3 but never its tier
   ("card rpg" stays a tier1 puzzle game). Tier comes from the primary genre only; the scope rules may
   lower it, nothing in inference raises it.
5. No hit at all ⇒ `puzzle_casual` axes with tier1, and the `infer` output flags `genre_guess: true`;
   in `co_architect` mode that is gate question 1.

## 3. Mixed genres: highest constraint wins, per axis

| axis | order (weakest → strictest) | resolution |
| --- | --- | --- |
| determinism | `none` < `replay_same_binary` < `lockstep_cross_platform` | max over primary + secondaries + explicit words ("deterministic", "replays" ⇒ ≥ replay; "lockstep", "rollback", "cross-play" ⇒ lockstep) |
| world_scale | `bounded_fp32` < `large_world_64bit` | 64-bit if any genre says so, or a stated extent > 10 km |
| xr_mode | `none` < `pcvr_openxr` < `hybrid_flat_and_vr` < `standalone_mobile_openxr` | strictest budget wins; `xr_targets` = every mode mentioned |
| sim_tick_hz, target_fps | numeric | max; explicit numbers in the prompt override |
| net | none < optional < lockstep/rollback/server-auth | union of models; one ADR per model actually shipped |
| dimensionality | 2d < 2_5d < 3d | max |
| blueprints | set | union |

Example: "roguelike RTS with rollback co-op" → primary `3d_rts_mass_units`; determinism
`lockstep_cross_platform`; net lockstep + rollback ⇒ the networking ADR must pick one for the slice.

## 4. Budgets and derived numbers

- `frame_budget_ms = 1000 / target_fps` (60 → 16.67, 90 → 11.11, 144 → 6.94, 30 → 33.33). Schema bounds:
  `target_fps` 30–240, `frame_budget_ms` 4–34, `sim_tick_hz` 10–240.
- Sim step `dt = 1 / sim_tick_hz`; ticks per rendered frame = `sim_tick_hz / target_fps` (racing: 2,
  shooter: 64/144 ⇒ interpolate render state, never tick at display rate).
- `max_input_latency_ms` default = `3 × frame_budget_ms` (sample → sim → render → present with
  `FRAMES_IN_FLIGHT = 2`), clamped to 5–200; XR overrides with the motion-to-photon target `20`.
- `memory_budget_mb` defaults (targets, not measurements): tier1 1024, tier2 4096, tier3 8192;
  `standalone_mobile_openxr` caps at 2048. A host `performance.*` value replaces the default.
- fp32 spacing at distance `d` metres is `2^(floor(log2 d) − 23)` m: 4 km → 0.49 mm, 10 km → 0.98 mm
  (the ≤ 1 mm limit itself ends at 16 384 m). A stated extent > 10 km forces `large_world_64bit`: at
  ~1 mm spacing there is no headroom left for accumulated error, which is why the open-world slice tests
  < 1 mm error at 10 km.

## 5. Platforms, team, timeline

| prompt words | `target_platforms` entry |
| --- | --- |
| pc, windows, steam | `windows_x64` |
| linux, steam deck | `linux_x64` |
| mac, macos | `macos_arm64` |
| iphone, ios / android, mobile | `ios_arm64` / `android_arm64` |
| quest, standalone vr | `standalone_xr_android` |
| ps5 / xbox / switch 2 | `ps5` / `xbox_series` / `switch2` (NDA SDKs: recorded, never verified by this skill) |
| web, browser, wasm | `web_wasm` |

No platform words ⇒ `windows_x64` + `linux_x64`. `verification_backends` come from
`.engine/host-capabilities.json`, never from the prompt: always `null` + `cpu_reference`, plus
`lavapipe`/`warp` when probed, plus `null_xr` (and `monado_headless` when probed) when `xr_mode != none`.

Team and timeline: `--team-size`/`--months` win. Otherwise parse "solo", "alone", "one-person" ⇒ 1;
"N devs|people|engineers" ⇒ N; "N months" ⇒ N; "N years" ⇒ 12·N; "game jam" ⇒ 0.25 months. Absent ⇒
team 1 and 12 months, written into `scope_assessment.rationale` as an assumption. Team-months =
team × months feeds the scope rules in `references/co-architect-protocol.md`.

## 6. Vertical slice per genre (profile `vertical_slice.acceptance`)

Each criterion is `{metric, comparator, value, unit}`. Numbers are acceptance **targets** the gate must
measure; none of them is a claim about existing hardware.

| genre | slice | acceptance |
| --- | --- | --- |
| bullet hell | 1 arena, 5000 bullets + 200 enemies | p99 frame ≤ 16.67 ms; 0 hot-path allocations (`HOT_PATH_SCOPE` counter); replay hash equal over 10000 ticks |
| rollback fighter | 2 characters, P2P over a jitter shim | 8-frame rollback under 150 ms jitter; 0 desyncs / 100000 ticks; save + load state ≤ 1 ms |
| RTS | 10000 units, flow field + ORCA | sim tick ≤ 10 ms @ 30 Hz on 8 workers; lockstep checksum equal on 2 peers |
| open world | 4 km² streamed traversal | p99 ≤ 16.67 ms; no hitch > 33 ms; position error < 1 mm at 10 km from origin |
| VR | 50 interactable props, hand grab | 90 Hz p99 ≤ 11.1 ms on the standalone profile; late-latch pose < 20 ms; stereo SSIM ≥ 0.98 per eye |
| platformer | 1 level, 200 sprites, tilemap | p99 ≤ 16.67 ms; replay hash equal over 3600 ticks |
| isometric ARPG | 300 agents on navmesh | p99 ≤ 16.67 ms; replay hash equal over 3600 ticks |
| competitive shooter | 16 simulated clients, bots | p99 ≤ 6.94 ms; replay hash equal; rewind window ≥ 200 ms |
| action adventure | 1 traversal + combat room | p99 ≤ 16.67 ms; replay hash equal over 3600 ticks |
| racing | 1 track, 8 cars | 120 Hz physics tick ≤ 4 ms; p99 ≤ 16.67 ms; replay hash equal |
| MMO | only after scope acceptance | single zone, 200 simulated clients, interest-managed bandwidth ≤ target set by ADR |
| puzzle / casual | 1 board, UI flow | p99 ≤ 16.67 ms; 0 hot-path allocations |

Bullet-hell acceptance as written into the profile:

```json
[
  {"metric": "frame_time_p99", "comparator": "<=", "value": 16.67, "unit": "ms"},
  {"metric": "hot_path_allocations", "comparator": "==", "value": 0, "unit": "count"},
  {"metric": "replay_hash_mismatches_10000_ticks", "comparator": "==", "value": 0, "unit": "count"},
  {"metric": "bullets_live", "comparator": ">=", "value": 5000, "unit": "count"},
  {"metric": "enemies_live", "comparator": ">=", "value": 200, "unit": "count"}
]
```

## 7. Checks before `init`

- `frame_budget_ms` equals `1000 / target_fps` to two decimals.
- `determinism != none` ⇒ a milestone gates `replay`; `world_scale == large_world_64bit` ⇒ a milestone
  requires `world-ecs-and-lwc`; `xr_mode != none` ⇔ `xr_targets` non-empty (`validate` enforces all three).
- `vertical_slice.assets_required` lists only capability roles; providers are bound later.
- Scope verdict ≠ `proceed` ⇒ switch to `co_architect` before scaffolding.
