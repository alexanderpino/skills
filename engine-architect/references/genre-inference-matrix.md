# Genre inference matrix

Turns a one-line request into `.engine/profile.json` axes, budgets and a vertical slice with numeric
acceptance. `python3 scripts/architect_ctl.py infer --prompt "<request>" [--team-size N] [--months N]` encodes
these rules and prints the result without writing anything; read its output against this file before
`init`. After inference, prune the module catalog by **evaluating its axes and include rules** against
the inferred profile (`assets/catalog/engine-reference-architecture.json`, procedure in
`references/reference-architecture.md`): that is evaluation, not a research step.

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
| `2d_arcade` | arcade, maze, pac-man, breakout, asteroids, space invaders (snake, retro weak) | 2d | 1 | 60 | 60 | replay_same_binary | fp32 | none | none | rendering, audio, ui |

`fp32` = `bounded_fp32`, `64-bit` = `large_world_64bit`. Tier n = `tier1_indie | tier2_aa | tier3_aaa`.

## 2. Keyword rules (as `infer` applies them)

1. Lower-case the prompt; keywords match as whole words or phrases. Each keyword has a weight: genre
   words 1, generic scale words 0.5 (`pixel`, `units`, `arena`, `aaa`, `rpg`, `casual`, `card`),
   `vr` 0.9, MMO words 2.
2. `fps` counts as a shooter keyword only when no number precedes it: "60 fps" is a frame-rate request,
   "an fps" is a genre.
3. Highest weighted score wins; a tie goes to the genre listed **first** in §1. `--genre ID` on
   `init`/`adopt` replaces scoring.
4. No keyword at all ⇒ `3d_action_adventure` (`2d_platformer` when the prompt says "2d"); the first
   rationale line says so. In `co_architect` mode that makes gate question 1 mandatory.

## 3. Axis overrides and mixed genres: highest constraint wins, per axis

`infer` takes every axis from the winning genre, then explicit words can only **raise** it:

| axis | raised by | result |
| --- | --- | --- |
| tier | `aaa` / `aa` (the latter only from tier1) | `tier3_aaa` / `tier2_aa` |
| determinism | "lockstep", "cross-platform determinism" / "deterministic", "replay" | `lockstep_cross_platform` / at least `replay_same_binary` |
| world_scale | open world, planet, space sim, large world, seamless world, `N km` ≥ 10, `N km2` ≥ 100 | `large_world_64bit` |
| xr | vr, xr, openxr, pcvr, quest, 6dof, virtual reality | §5 |
| target_fps | first `N fps` / `N hz` (clamped 30–240); any XR ⇒ ≥ 90 | explicit value |
| sim_tick_hz | `N hz sim` / `N hz tick` / `N hz server` | explicit value; VR genre ⇒ tick ≥ fps |
| net | multiplayer, online, co-op, netcode, pvp, networked | server-authoritative + prediction when the genre had none or optional |

`infer` does **not** merge secondary genres. A mixed prompt resolves to one genre, and the other genres'
constraints are lost unless you restore them. The architect's review rule: for every genre the prompt
also names, compare each axis with §1 and keep the **strictest** (determinism `none` <
`replay_same_binary` < `lockstep_cross_platform`; `bounded_fp32` < `large_world_64bit`; higher tick and
fps; dimension 2d < 2_5d < 3d; blueprints united). Restore a lost constraint by adding its explicit word
to the prompt (the prompt is recorded in the profile) or by `--genre` for the genre whose hot path is
the slice; then re-run `infer`.

Worked case, real output: "roguelike RTS with rollback co-op" scores `roguelike` 1, `rts` 1, `rollback`
1; the tie goes to `2d_bullet_hell_roguelike` (tier1, `replay_same_binary`, net server-auth because of
"co-op"). Strictest per axis is the RTS: 3d, lockstep. Re-run as "deterministic lockstep roguelike RTS
with 10,000 units, online co-op" ⇒ `3d_rts_mass_units`, tier2, `lockstep_cross_platform`, lockstep net.

## 4. Budgets and derived numbers

- `frame_budget_ms = 1000 / target_fps`, rounded to 2 decimals (60 → 16.67, 90 → 11.11, 144 → 6.94,
  30 → 33.33). Schema bounds: `target_fps` 30–240, `frame_budget_ms` 4–34, `sim_tick_hz` 10–240.
- `dt = 1 / sim_tick_hz`; ticks per rendered frame = `sim_tick_hz / target_fps` (racing 2; shooter
  64/144 ⇒ interpolate render state, never tick at display rate).
- `max_input_latency_ms` per genre (targets): platformer 66, bullet hell 66, fighter 50, ARPG 100,
  RTS 150, shooter 40, open world 100, action adventure 80, VR 20 (motion-to-photon), racing 50, MMO
  150, puzzle 100, arcade 66.
- `memory_budget_mb` (targets): tier1 1024, tier2 4096, tier3 8192; capped at 2048 when any target is
  `standalone_xr_android`, `android_arm64`, `ios_arm64` or `switch2`.
- Content residency: largest level × level count (genre default, overridden by "N levels/stages/maps",
  "single screen", ×4 for "4k textures"/"photoreal") against `memory_budget_mb / 2` → `resident`,
  `per_level` or `streamed` (always `streamed` for `large_world_64bit` or "open world"/"seamless").
  Arcade 4 MB × 1, platformer 40 MB × 40 (per_level), open world 6000 MB × 20 (streamed).
- fp32 spacing at distance `d` metres is `2^(floor(log2 d) − 23)` m: 4 km → 0.24 mm, 8 km → 0.49 mm,
  10 km → 0.98 mm (spacing ≤ 1 mm ends at 16 384 m). A stated extent ≥ 10 km forces `large_world_64bit`: at ~1 mm spacing
  no headroom is left for accumulated error, which is why the open-world slice tests ≤ 1 mm at 10 km.

## 5. XR, platforms, backends, team, timeline

XR: VR words + "standalone"/"quest"/"mobile vr" ⇒ `standalone_mobile_openxr`; "pcvr"/"tethered"/
"steamvr" add `pcvr_openxr`; "flat and vr", "optional vr", "vr mode", "hybrid", or VR words in a non-VR
genre ⇒ `hybrid_flat_and_vr`; bare "vr" ⇒ `pcvr_openxr`. `xr_targets` lists every mode found.

`target_platforms` always starts with `windows_x64` + `linux_x64`, then adds: consoles → `ps5` +
`xbox_series`; ps5/playstation → `ps5`; xbox → `xbox_series`; switch → `switch2`; mobile → `android_arm64` + `ios_arm64`;
android; ios/iphone/ipad; mac/macos/apple silicon → `macos_arm64`; web/browser/wasm → `web_wasm`;
standalone XR → `standalone_xr_android`. `--platforms a,b` replaces the list. Console SDKs are under NDA:
recorded, never verified by this skill.

`verification_backends`: `null`, `cpu_reference`, `lavapipe`; `warp` with Windows; `metal` with
macOS/iOS; `null_xr` with XR, plus `monado_headless` when `.engine/host-capabilities.json` lists it.
These are what the gates need; `probe-host` says what this machine has, and a missing one makes its
gate FAIL with a reason, never skip.

Team and timeline: `--team-size`/`--months` win. Else "solo", "alone", "one-person" ⇒ 1; "team of N",
"N people/devs/developers/engineers/programmers/members" ⇒ N; "N months"; "N years" ⇒ 12·N. Unstated ⇒
the scope check assumes team 1 and 12 months and says so in `rationale`. Team-months = team × months
feeds the verdict rules in `references/co-architect-protocol.md`.

## 6. Vertical slice per genre (profile `vertical_slice.acceptance`)

Each criterion is `{metric, comparator, value, unit}`; `budget` = `frame_budget_ms`. These are
acceptance **targets** the gates measure, never claims about existing hardware.

| genre | slice | acceptance |
| --- | --- | --- |
| bullet hell | arena wave | ≥ 5000 bullets + ≥ 200 enemies; p99 ≤ 16.67 ms; 0 hot-path allocations per frame; 0 replay-hash mismatches over 10000 ticks |
| rollback fighter | versus match, 2 peers | rollback window ≥ 8 frames; 150 ms jitter tolerated; 0 desyncs / 100000 ticks; save + load ≤ 1 ms; p99 ≤ budget |
| RTS | lockstep battle | ≥ 10000 units; sim tick ≤ 10 ms on 8 workers @ 30 Hz; 0 lockstep checksum mismatches on 2 peers; p99 ≤ budget |
| open world | streamed traversal | ≥ 4 km² streamed; p99 ≤ 16.67 ms; 0 hitches > 33 ms; camera-relative error ≤ 1 mm at 10 km |
| VR | two-handed physics sandbox | 90 Hz p99 ≤ 11.11 ms on the standalone profile; late-latched pose ≤ 20 ms; 50 props stable under two-handed grab; stereo SSIM ≥ 0.98 per eye |
| platformer | 3-screen level | p99 ≤ budget; 0 hot-path allocations; 0 replay mismatches over 10000 ticks; ≤ 50 draw calls |
| isometric ARPG | dungeon floor | ≥ 300 enemies; navigation update for 300 agents ≤ 2 ms; p99 ≤ budget; 0 hot-path allocations |
| competitive shooter | arena match with bots | p99 ≤ budget (6.94 ms at 144 fps); server tick = 64 Hz; 0 hit-registration mismatches at 100 ms RTT; ≤ 5 prediction corrections per minute |
| action adventure | combat encounter | ≥ 20 enemies; p99 ≤ budget; 0 hot-path allocations; 0 replay mismatches over 10000 ticks |
| racing | time trial | physics tick = 120 Hz; 8 AI cars; p99 ≤ budget; 0 replay mismatches over 10000 ticks |
| MMO | single-zone soak (only after scope acceptance) | ≥ 500 simulated clients; server tick ≤ 50 ms; ≤ 64 kbps per client; p99 ≤ budget |
| arcade | maze chase loop | p99 ≤ budget; 0 hot-path allocations; 0 replay mismatches over a scripted 3-minute run |
| puzzle / casual | match-3 board | cascade resolution ≤ 1 ms; p99 ≤ budget; 0 hot-path allocations; 0 replay mismatches |

Bullet-hell acceptance as `infer` writes it:

```json
[
  {"metric": "simultaneous_bullets", "comparator": ">=", "value": 5000, "unit": "count"},
  {"metric": "simultaneous_enemies", "comparator": ">=", "value": 200, "unit": "count"},
  {"metric": "frame_time_p99", "comparator": "<=", "value": 16.67, "unit": "ms"},
  {"metric": "hot_path_allocations_per_frame", "comparator": "==", "value": 0, "unit": "count"},
  {"metric": "replay_hash_mismatches_over_10000_ticks", "comparator": "==", "value": 0, "unit": "count"}
]
```

## 7. Checks before `init`

- `frame_budget_ms` equals `1000 / target_fps` to two decimals.
- `determinism != none` ⇒ a milestone gates `replay`; `world_scale == large_world_64bit` ⇒ a milestone
  requires `world-ecs-and-lwc`; `xr_mode != none` ⇔ `xr_targets` non-empty (`validate` enforces all three).
- `vertical_slice.assets_required` lists only capability roles; providers are bound later.
- Scope verdict ≠ `proceed` ⇒ switch to `co_architect` before scaffolding.
