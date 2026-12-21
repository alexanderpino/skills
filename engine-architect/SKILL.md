---
name: engine-architect
description: Designs, prunes, audits, and evolves game engine architectures—from modern 2D indie games to 2027 3D AAA renderers and open-world engines—producing a validated .engine/ contract. Use for greenfield pitches, team/timeline feasibility pushback, brownfield codebase audits, or mid-build engine ADRs. Do NOT use for gameplay scripting in Unity/Unreal/Godot, textbook engine theory, writing or debugging engine code (use engine-builder), non-game software architecture (use principal-architect), BRDF shader math (use physically-based-rendering), or terrain/water algorithms (use gaia).
---

# Engine Architect

Define engine boundaries, module DAGs, budgets, invariants, and vertical-slice roadmaps before implementation starts. Emit or update a validated `.engine/` contract (`profile.json`, `architecture.md`, `roadmap.md`, `adrs/`); leave source code, shaders, and build scripts to `engine-builder`.

## Scope & Sibling Delegation

| Request Type | Action |
| --- | --- |
| Engine pitch, subsystem pruning, feasibility gate, brownfield audit, or engine ADR | Run this workflow |
| Non-game software architecture, cloud HLD, STRIDE threat model | Route to `principal-architect` |
| Writing or debugging engine source modules, shaders, or build files | Refuse source/build edits here; defer implementation to `engine-builder` |
| BRDF/BSDF math, OpenPBR, MaterialX, precomputed LUTs | Define material table & budget seam here; delegate math to `physically-based-rendering` |
| Heightfield terrain, erosion, Gerstner/FFT waves, shallow-water solvers | Define render-graph pass, compute budget & authority seam here; delegate algorithms to `gaia` |
| Unity, Unreal, or Godot gameplay scripting, or textbook Q&A with no repo/pitch | Answer directly or decline; do not emit `.engine/` |

## Entry Modes

1. **Greenfield:** Engine pitch without `.engine/` -> interrogate constraints, run feasibility gate, prune, emit `.engine/`.
2. **Brownfield Audit:** Existing engine codebase -> inspect real build manifests and source dependencies before making architectural claims.
3. **ADR Evolution:** Existing `.engine/profile.json` changing stack, capability, or scope -> preserve existing `mode`, trace DAG/budget blast radius, author ADR, re-validate.

## Branch-Loaded Reference Map

Read only the references matching the active branch:

| File | Load When |
| --- | --- |
| `references/invariants.md` | Always before emitting or auditing `.engine/` |
| `references/capability-matrix.md` | Always when profiling capabilities, checking cost bands, or choosing/overriding stack |
| `references/feasibility-and-brownfield.md` | Always before locking scope (`ship_game` capacity or `engine_rd` collision check), Brownfield Audit, or ADR Evolution |
| `references/2d-indie-patterns.md` | Only when `dimension` is `2d` or `2.5d` (`T0`, `T1`, 2D hybrids, HD-2D seams) |
| `references/3d-aa-patterns.md` | When `dimension` is `3d` (`T2` baseline + shared seams for `T3`), OR `2.5d` enabling `forward_plus`/`deferred_pbr`/`custom_renderer`/`pbr_materials`/`upscaling_seam`/`streaming`/`water_terrain_seam`/`physics: "3d_rigid"`/`editor: "embedded_debug_ui"` |
| `references/2027-aaa-patterns.md` | In addition to `3d-aa-patterns.md`, only when `tier_anchor` is `T3_2027_3d_aaa` or enabling `gpu_driven_visbuffer`, `meshlets`, `virtual_shadow_maps`, `rtgi`, `open_world`, `large_world_coords`, `fiber_dag`, `c_abi_external`, or two-phase HZB occlusion culling |
| `assets/profile.schema.json` & `assets/adr-template.md` | When authoring `.engine/profile.json` and `.engine/adrs/NNNN-*.md` |

## Execution Protocol

### 1. Gather Facts & Probe Host

- **Brownfield:** Follow `references/feasibility-and-brownfield.md` section 2 to inspect build manifests, include graphs, tick loops, and test entrypoints before claiming any existing structure.
- **Greenfield:** Extract `goal_lens`, `team`, `target_platforms`, and hard constraints. If ambiguity changes scope, `goal_lens`, or platforms, ask once in one batched list before drafting `.engine/`.
- **Host toolchain:** Run `python <skill_dir>/scripts/validate_contract.py --probe-host` before locking `stack` and reconcile choices with installed binaries (document cross-target intent if targeting another OS).

### 2. Classify Orthogonally & Run Feasibility Gate

- Configure `goal_lens`, `tier_anchor`, individual `capabilities`, and stack/ADR overrides per `references/capability-matrix.md`.
- Evaluate `cost_pm` vs `effective_capacity_pm` per `references/feasibility-and-brownfield.md`. When either feasibility pushback trigger fires, **stop and push back** before writing `.engine/`—do not silently bless an overscoped plan without explicit user confirmation and an accepted `scope` ADR.

### 3. Emit `.engine/` Contract & Validate

Author `.engine/profile.json`, `architecture.md`, `roadmap.md` (`M0..Mn` with `non_goals` and runnable `headless_gates`), and `adrs/NNNN-*.md`, enforcing all 8 laws in `references/invariants.md`. Run:

```bash
python <skill_dir>/scripts/validate_contract.py <target_project>/.engine --json
```

Fix every reported violation until exit code `0`.

## Completion Criteria

- **Out-of-scope Q&A / Feasibility Pushback Stop:** No engine code or unapproved overscoped `.engine/` emitted; capacity math, pruned options, or off-the-shelf redirect stated directly.
- **Emitted or Updated `.engine/` Contract:**
  - Zero engine source files, shaders, or build scripts created or edited.
  - `.engine/profile.json` `language`, `build_system`, `graphics_api`, and `shader_language` slots reconcile with `--probe-host` output (or document cross-target intent).
  - Brownfield audits cite verified `path:line` evidence separating observed cycles/debt from the converged target DAG.
  - `validate_contract.py <project>/.engine` exited `0` after the last `.engine/` edit.
  - External sibling handoffs (`engine-builder`, `physically-based-rendering`, `gaia`) are named explicitly.
