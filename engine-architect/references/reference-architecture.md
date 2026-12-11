# Reference architecture catalog: prune, don't research

`assets/catalog/engine-reference-architecture.json` is the complete engine skeleton (6 axes, 36
modules); `assets/catalog/catalog.schema.json` fixes its shape and rule semantics. The architect
**evaluates and crosses off**; it does not research again what the catalog has verified. The skill's
copy is **read-only at runtime**. `scripts/architect_ctl.py` is the evaluator: `infer` prints the
pruning, `init`/`adopt` write `.engine/pruning.json` and generate milestones from it, and
`prune --root R [--write]` re-evaluates after a profile edit (exit 1 on conflicts). Worked examples
(Pac-Man, a 40-level platformer, open-world VR): `references/pruning-worked-examples.md`.

## 1. Axes, modules, rules

- **Axes** (`determinism`, `world_scale`, `xr_mode`, `net_model`, `dimensionality`, `scale_tier`) reshape
  the architecture. Each value lists `forces_modules`, `excludes_modules`, `requires`, `adds_gates`,
  `constraints` (copied verbatim into ADR Context).
- **`net_model`** (`none | rollback_p2p | lockstep | server_authoritative | distributed`) is derived:
  the networking `choice` if it equals a value; else the first `choice_keywords` entry contained in the
  lower-cased choice (`architect_ctl.py` writes text such as "server-authoritative, client prediction +
  lag compensation" → `server_authoritative`); else `genre_defaults[genre]`. The pruning ADR records
  it; the profile keeps the CLI's text. Changing the model: superseding ADR first, then the profile.
- **Rules**: `when` matches if ANY group matches; a group matches if ALL its conditions hold. Ops
  `eq | ne | in | gte | lte`; on array fields `eq` = contains, `ne` = lacks, `in` = intersects;
  `gte`/`lte` use the axis `ordinal`. Rules read profile fields only; tier3-only modules
  (`work_graphs`, `virtual_geometry`, `motion_matching`, `server_meshing`) are gated by rules.
- **Content residency** (`performance.content_residency`) is a measured switch, not a genre label:
  `infer` estimates the largest level and the total content (`level_estimate_mb`,
  `content_estimate_mb`) and compares them with half of `memory_budget_mb`: everything fits →
  `resident` (no `streaming`, synchronous `io` at startup); the largest level fits → `per_level`
  (`streaming` kept as per-level load/unload); otherwise, or `large_world_64bit` → `streamed`. XR
  values add the no-stall streaming constraint; `standalone_mobile_openxr` conflicts with `streamed`
  and with tier3 (the maximal design is not consistent: drop standalone or cut content density).
- **Effective default** of a kept module: the first `conditional_defaults` entry whose `tiers` hold the
  profile tier and whose `when` matches, else `tier_defaults[tier]`. That is how genre exceptions are
  data: own HAL, own-HAL frame graph and `gpu_driven_culling` for RTS / shooter / open world at tier2
  (every other tier2 profile stays inside SDL_GPU), the archetype ECS for the tier2 RTS, grid + Box2D
  for bullet hell, fixed-point hitboxes for the fighter, one netcode row per `net_model`.

## 2. Layer ranks

`layer_rank` = the CMake target rank; edges go lower, or equal within the **same** target (stricter than
`cmake/EngineLayering.cmake`; new targets use `engine_add_layer(<t> RANK <n>)`). 0 `engine_pal`:
platform. 1 `engine_core`: core, memory, math. 2 `engine_systems`: jobs, io, input, audio, rhi, shaders,
renderer and its sub-features, vfx, xr, assets, media, physics, animation, motion_matching, ui, online.
3 `engine_world`: ecs, sim, streaming, camera, scripting, ai, net, server_meshing; `engine_tools`
(offline): tools. 4 `engine_app`: game; `engine_editor` (dev only): editor. 5 `engine_tests`.

## 3. When to prune

Prune only the profile that will be built: autonomous after `init`; co-architect only after stage 2
(`references/co-architect-protocol.md` §6). Option B (existing engine): no pruning. Option A: prune the
reduced profile (solo-MMO option A, an online tier2 ARPG, keeps 28: no streaming, no tier3 extensions).
Option C: prune as asked (the solo MMO keeps 34) and list kept tier3 modules as accepted risks.

## 4. Pruning procedure (init, adopt, extend)

1. **Axes first.** A failed `requires` (`rollback_p2p` without `lockstep_cross_platform`) is a
   conflict. Constraints and `adds_gates` apply whatever the modules say.
2. **Module rules.** Excluded when listed in an axis `excludes_modules` or matching `exclude_when`;
   otherwise kept when axis-forced, `always`, or matching `include.when`. Exclusion beats inclusion; an
   axis force colliding with an exclusion is a conflict. Not kept ⇒ `seam_only` when `m0_seam` and the
   M0 skeleton was copied (green-field without `--no-skeleton`): the files in `seam.m0_files` already
   hold the seam and its Null backend; keep them, build nothing more. Otherwise `crossed_off`.
3. **Closure.** A kept module with a non-kept `depends_on` entry is a conflict. Conflicts stop: change
   an axis by ADR or switch to `co_architect`.
4. **Reconcile with the milestones** (done by `infer`/`init`/`adopt`; check it, do not redo it).
   - A blueprint with no kept module is dropped from its milestone; a milestone left with none is
     not generated (Pac-Man: no job system, physics or frame-graph milestone). A default's
     `built_by` names the blueprint that builds it (2D tier1 `renderer` = sprite batcher, built by
     `rendering-2d-and-3d`).
   - A kept module with no milestone gets one (navigation, animation, audio, UI) or joins its host
     milestone (`math` → World, `renderer` → Rendering). Later additions: `extend --feature`.
   - A `profile.subsystems` entry whose module is crossed off: the ADR says where the choice lives or
     that it is void. A kept module's entry is `{choice, fallback}` from its effective default; edit
     `.engine/profile.json` only where the CLI text disagrees, then `validate`.
5. **Record.** One ADR via `scripts/architect_ctl.py new-adr --status Accepted`, *"Reference
   architecture pruning (catalog <catalog_version>)"*: status table with the rule that fired per row,
   derived `net_model`, axis constraints, void blueprints, extend calls, subsystem edits. ADRs bind
   the builder: this ADR narrows milestones; `milestone_hint.phase` orders `extend` additions.

The evaluator is `prune_profile()` in `scripts/architect_ctl.py`; its unit tests pin the semantics
(Pac-Man never keeps a tier3 module, streaming follows the memory budget, standalone open-world VR is a
conflict). Evaluate by hand only to explain a row, never to override the CLI's result.

## 5. Research policy: no web research for fresh entries

Check **kept** modules only. Stale = `research.verified_on` older than `max_age_days` (183), or
`volatile` and older than `volatile_max_age_days` (90). Fresh entries are used as written: no web search,
no source fetch. A stale entry gets exactly its `recheck` question, starting from `sources`; "probe at
build time" pins are resolved locally (vcpkg port version, `probe-host`). Findings go to the **target
repo** as an ADR (what, date, source) plus the `profile.subsystems` choice, never into the skill catalog:
a per-project edit would change every other project's defaults and lose the provenance. A catalog
refresh is skill maintenance (pins, `verified_on`, `catalog_version`, repository validator).

## 6. Why data, not generated stubs; host layouts

- Only **kept** modules get code; `crossed_off` gets no directory, target or empty test: thirty empty
  modules would slow every build, match host path rules for absent code and break the no-placeholder
  rule. `extend` brings one back by re-running §4.
- Paths follow `engine/<module>/{include,src}` plus `game/src/`, `tests/`, `tools/<name>/`.
  Sub-features nest under their parent (`engine/renderer/features/virtual_geometry/`,
  `engine/net/meshing/`), so a host rule on `engine/renderer/**` covers them. Path → blueprint is the
  longest prefix in the blueprint path table; `engine/camera/`, `engine/online/`, `engine/media/` are
  not in it, so the module's `blueprint` field decides. Load host rules whose globs match the `path`
  before writing (`references/host-framework-cooperation.md`).
- Brown-field: no skeleton is copied, so no `seam_only`; a kept module the host already implements is
  "kept (inherited at `<host path>`)"; never move code to fit (`references/brownfield-adoption.md`).

## 7. Adding a module (skill maintenance)

1. `id`, `path` under the blueprint's paths, `layer_rank` + `cmake_layer_target` obeying §2; seam
   triple, with `m0_files` only for files in `assets/m0_skeleton/` that declare the interface.
2. `blueprint` + its shared ladder (joined with ` → ` it equals the row); rules on profile fields;
   `tier_defaults` null exactly where rules never keep it; a `fallback` in every default when
   `profile_subsystem` is set; `research` with date and sources.
3. Validate: schema, unique module and axis ids, acyclic edges, and a sweep of the 12 genre rows
   (`references/genre-inference-matrix.md`) × tiers × XR modes × net models: only axis conflicts.

## 8. Worked pruning

Four profiles end to end (removed, downshifted, switched, conflicting):
`references/pruning-worked-examples.md`. Bullet hell (tier1, 2d, `resident`): 22 kept; `jobs`,
`streaming`, `net`, `online`, `editor`, `animation` and the tier3 extensions crossed off; `xr`
seam_only; `M2` builds only `core-memory-and-cpp23`; the renderer is the SDL_GPU sprite path.
Open world, team 30 (tier3, `streamed`): 32 kept; only `net`, `online`, `server_meshing` crossed off.
