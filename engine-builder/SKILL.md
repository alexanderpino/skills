---
name: engine-builder
description: Implements and verifies custom game engine milestones (2D indie through 2027 3D AAA) from an .engine/ contract. Activates when implementing agreed milestones in .engine/roadmap.md, debugging or fixing engine subsystems, or refactoring brownfield engine debt; excludes greenfield engine pitching (use engine-architect), non-game software (use principal-architect), Unity/Unreal/Godot gameplay scripting, conceptual/textbook Q&A, BRDF shader math (use physically-based-rendering), and terrain/water algorithms (use gaia).
---

# Engine Builder

Execute one `.engine/` milestone at a time through fail-first tests and mechanical verification gates (`references/milestone-loop.md` owns escalation and git/build hygiene rules; `references/verification-gates.md` owns receipt status requirements).

## Scope & Sibling Delegation

| Request Type | Action |
| --- | --- |
| Build `.engine/roadmap.md` milestone (`M0..Mn`), fix engine subsystem bug, or clean brownfield `M0` debt | Run this workflow |
| Missing `.engine/`, undeclared capability, stack swap, layer shortcut, or budget overrun | Halt coding and escalate to `engine-architect` |
| BRDF/BSDF math, OpenPBR, MaterialX, precomputed LUTs | Route shader math to `physically-based-rendering` |
| Terrain generation, erosion, Gerstner/FFT waves, shallow-water solvers | Route terrain/water algorithms to `gaia` |
| Non-game architecture, Unity/Unreal/Godot scripting, or textbook Q&A | Redirect to `principal-architect` or answer directly |

## Branch-Loaded Reference Map

Read only the files matching the target milestone and `.engine/profile.json` capabilities:

| File | Load When |
| --- | --- |
| `references/milestone-loop.md` | Always at start (intake order, Red->Green workflow, brownfield `M0`, escalation & hygiene) |
| `references/verification-gates.md` | Always before building or verifying (gate matrix, `verify_milestone.py` CLI, legacy trap rules) |
| `references/core-sim-traps.md` | Layer 0–3 core containers, allocators, jobs, fixed-step, physics, ECS, rollback, lag-comp, quats, or audio |
| `references/rendering-2d-3d-traps.md` | Rendering/shaders (`1a` `2d` & all `2.5d` sprite/atlas pipelines, `1b` `2.5d` depth/billboards, `2` Shared GPU/Shader/FG/Swapchain & `SDL_GPU` contract when programmable GPU/`shader_language != "none"`, `3` `3d` or `2.5d` with `forward_plus`/`deferred_pbr`/`custom_renderer`/`pbr_materials`/`upscaling_seam`/`virtual_shadow_maps`/`rtgi`, `4` Water Authority (`water_terrain_seam != "none"`)) |
| `references/streaming-editor-traps.md` | Only when `profile.json` enables `streaming`, `large_world_coords`, `editor: "c_abi_external"`, or `3d` / 3D-lit `2.5d` offline asset cooking |
| `assets/verification-receipt.schema.json` | Validating or inspecting JSON output from `scripts/verify_milestone.py` |

## Execution Loop

1. **Contract Intake:** Read `.engine/` contracts via `references/milestone-loop.md` Section 1; trigger escalation before editing if any Section 3 conflict holds.
2. **Red Test & Active Traps:** Write or run a failing headless test for `milestones[M].headless_gates`, consulting the active branch trap tables above upfront.
3. **Implement Vertical Slice:** Build strictly `delivers_capabilities` inside declared module layers and `hot_path: true` rules while keeping `non_goals` untouched.
4. **Verify Deterministically:** Run `scripts/verify_milestone.py` per `references/verification-gates.md` Section 2 until every active check passes cleanly.

## Completion Criteria

- **Escalation / Out-of-Scope Stop:** Halted before source edits, cited the `.engine/` conflict or sibling boundary, and left `.engine/` intact.
- **Milestone Complete:**
  - Failing Red test ran before implementation and passed after the final edit.
  - Only declared `delivers_capabilities` implemented (`non_goals` untouched).
  - `verify_milestone.py` emitted a `verification-receipt.schema.json`-valid receipt passing every active gate required in `references/verification-gates.md` Section 2 (`verdict: "pass"`).
  - Any skipped optional shader compilers (`skipped_not_installed`) or open risks reported verbatim.
