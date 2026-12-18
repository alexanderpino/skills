# Feasibility Pushback, Brownfield Audits & ADR Evolution

## 1. Feasibility Pushback (`ship_game` vs `engine_rd`)

Sum `cost_pm` using the canonical table in `references/capability-matrix.md`. Compute available capacity as:

`effective_capacity_pm = team.size * team.timeline_months * experience_factor`

Where `team.size` counts **engine-capable programmers** (exclude pure art/design/QA headcount) and `experience_factor` is: `solo_hobby: 0.5`, `indie: 0.8`, `veteran: 1.0`, `studio: 0.85`.

| Lens | Threshold (Enforced by `validate_contract.py`) | Required Action |
| --- | --- | --- |
| `ship_game` | `cost_pm > 0.50 * effective_capacity_pm` (reserve >= 50% of programmer capacity for gameplay, UI, content tooling, and shipping polish) | **Stop and push back** before writing `.engine/`. Present the gap explicitly, propose 2–3 pruned paths (lower tier, chunked world, drop RTGI/VSM/external editor), and note once if an off-the-shelf engine fits the deadline better. Emit an overscoped `ship_game` contract only if the user insists AND records an accepted `scope` ADR (`feasibility.verdict: "acknowledged_risk"`). |
| `engine_rd` | `cost_pm > 1.50 * effective_capacity_pm` (multiple orthogonal `T3` deep slices collide) | Prune every unrelated production subsystem (`physics`, `networking`, `audio`, `editor` -> `"none"`; `streaming` -> `false` unless streaming is the R&D slice) and lock milestone `non_goals`. If multiple target R&D slices still exceed `1.50x`, stop and prioritize one slice first (or require an accepted `scope` ADR). |

### Worked Scoping Examples

| Prompt | Lens & Tier | Kept Capabilities | Pruned / Refused |
| --- | --- | --- | --- |
| `"Solo 2D top-down Zelda action RPG, 10 months"` (`8.0 pm` eff; 50% = `4.0 pm`) | `ship_game`, `T1_modern_2d` | `2d_lit`, `aabb_grid`, `single_thread`, `level_load`, `basic_mixer`, `hot_reload_data` (`1.30 pm`) | Pruned: 3D, ECS, worker threads, external editor, Vulkan abstraction, netcode |
| `"4-dev HD-2D tactical RPG, 18 months"` (`57.6 pm` eff; 50% = `28.8 pm`) | `ship_game`, `2.5d` (`forward_plus`) | `2.5d`, `forward_plus`, `pbr_materials`, `taa`, `heightfield`, `3d_rigid`, `worker_pool`, `spatial_bus`, `embedded_debug_ui` (`10.45 pm`) | Pruned: VisBuffer, meshlets, VSM, open-world streaming, external C-ABI |
| `"6-studio-dev 3D AA co-op extraction shooter, 20 months"` (`102.0 pm` eff; 50% = `51.0 pm`) | `ship_game`, `T2_modern_3d_aa` | `3d`, `deferred_pbr`, `pbr_materials`, `taa`, `chunked` + `streaming`, `worker_pool`, `3d_rigid`, `coop_relay`, `spatial_bus`, `embedded_debug_ui` (`15.50 pm`) | Pruned: meshlets, VSM, RTGI, open-world LWC, fiber DAG, external C-ABI |
| `"Solo 2027 AAA VisBuffer + VSM renderer showcase, 9 months"` (`9.0 pm` eff; R&D cap = `13.5 pm`) | `engine_rd`, `T3_2027_3d_aaa` | `gpu_driven_visbuffer`, `meshlets`, `virtual_shadow_maps`, `pbr_materials` seam, `taa`, `worker_pool` (`13.0 pm`) | Pruned: `physics`, `networking`, `audio`, `streaming`, `c_abi_external` editor |
| `"Solo open-world 2027 3D AAA RPG to ship on Steam in 14 months"` (`11.2 pm` eff; 50% = `5.6 pm`) | `ship_game` -> **Pushback** | Present cost gap (`~53–56 pm` with AAA multiplier vs `5.6 pm`); propose chunked `T2` AA or off-the-shelf engine | Refused silent full `T3` `profile.json` unless user confirms descoping or signs `scope` ADR |

Record the feasibility outcome cleanly in `profile.json`'s optional `feasibility.verdict` (`"feasible"` when within cap, `"pruned"` when trimmed from an initially larger pitch, or `"acknowledged_risk"` with a `scope_adr` when proceeding above cap).

## 2. Brownfield Repo Audit Protocol (`mode: "brownfield"`)

Never invent modules, threading guarantees, or render pipelines absent from the codebase. Inspect real evidence first:
1. **Build & dependency manifests:** `CMakeLists.txt`, `Cargo.toml`, `build.zig`, `*.csproj`, submodule/package locks.
2. **Source include/import graph:** Actual directory boundaries (`src/`, `engine/`, `shaders/`, `editor/`) and whether lower layers include higher layers or UI/physics headers leak into core.
3. **Simulation & allocation discipline:** Fixed vs variable timestep usage, raw heap allocations or growing containers inside tick/render loops.
4. **Existing test & CI entrypoints:** Headless tests vs window-only executables.

Separate brownfield output strictly into:
- **Observed Architecture:** modules, real dependency edges (including existing cycles/inversions), active capabilities, and missing gates grounded in cited `path:line` evidence.
- **Debt & Remediation Plan:** prioritized refactors packaged into `.engine/roadmap.md` (`M0` cleanup before new features) + ADRs.
- Encode the *target converged DAG* in `.engine/profile.json` (validated clean by `validate_contract.py`) while `.engine/architecture.md` and `M0` document observed violations to resolve first.

## 3. Mid-Build ADR Evolution

When an existing `.engine/profile.json` changes stack, capability, or scope mid-build:
1. Read `.engine/profile.json`, `architecture.md`, `roadmap.md`, and existing `adrs/` (keep the project's existing `mode`: `"greenfield"` or `"brownfield"`).
2. Trace impact across **Layer DAG**, **Hot-Path/Determinism**, **Budgets** (`frame_time_ms`, `ram_mb`, `vram_mb`, `streaming_io_mb_s`), and **Milestones**.
3. Draft `adrs/NNNN-<slug>.md` from `assets/adr-template.md` with a concrete `## Exit Ramp` (trigger + bounded migration path).
4. Update `.engine/profile.json`, `architecture.md`, and `roadmap.md`, then run `scripts/validate_contract.py .engine` until exit code `0`.
