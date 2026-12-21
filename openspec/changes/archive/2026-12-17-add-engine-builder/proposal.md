# Proposal

## Why

The archived `game-engine-guru` skill acted as an encyclopedia of generic engine code, while the `claude/friendly-cerf-kmhcqf` draft of `engine-builder` bundled a 1.5k-line git wrapper (`builder_ctl.py`), an 84-file M0 C++ skeleton, 16x450-line uncompiled code-dump blueprints full of bugs, bespoke asset cookers/linters, and a Vulkan-hardcoded verification script that broke 2D and `SDL_GPU` engines. Adding a lean, contract-driven `engine-builder` skill completes the two-skill architecture (`engine-architect` designs and validates `.engine/`; `engine-builder` implements `.engine/` milestones cleanly across 2D indie through 2027 3D AAA without drift or regressions) under the strict rules of `AGENTS.md`.

## What Changes

- Add Skill #2: `engine-builder/` as a compact, model-invocable, progressively disclosed skill complying with `AGENTS.md`:
  - `engine-builder/SKILL.md` (lean imperative router executing `.engine/` milestones one vertical slice at a time via Red->Green->Headless Gate, escalating contract blockers back to `engine-architect`).
  - 5 compact, branch-loaded `references/*.md` files replacing uncompiled blueprint dumps with non-obvious failure traps, invariants, and verification matrices:
    - `milestone-loop.md` (contract intake, vertical-slice loop, Red->Green discipline, brownfield M0 debt cleanup, architectural escalation triggers, build/sandbox hygiene without wrapping git).
    - `verification-gates.md` (profile-aware gate matrix across `T0`–`T3` and C++/Rust/Zig/C#: warnings-as-errors, conditional shader cross-compilation, determinism/hash gates, layer boundary enforcement, zero hot-path allocation checks, budget telemetry).
    - `core-sim-traps.md` (generational handle `alive`-before-`generation` & sentinel `0`, allocator reset/alignment, fixed-step accumulator clamp, ECS zero-size tag suppression, fiber deque ordering & false sharing, rollback abort on failed snapshot save, lag-comp inclusive bounds & spawn/despawn checks, smallest-three quat `65534` symmetric range & NaN guard, voice eviction NaN-safe sort, rejecting legacy `shared_ptr`/OOP/`Bullet`/`std::mutex` hot paths).
    - `rendering-2d-3d-traps.md` (2D texel snap vs subpixel shimmer, sort keys, atlas bleed, premultiplied alpha; 3D Reverse-Z `[1..0]` + `min(2x2)` HZB + NPOT edge rounding, behind-camera `W <= 0` cull bug, Phase 1/2 occlusion candidates, dual-target `#if defined(__spirv__)` DXIL/SPIR-V guards, bindless deferred deletion, VSM dirty vs static page caching, input-res closest-depth motion vectors, plus explicit seams to `physically-based-rendering` and `gaia`).
    - `streaming-editor-traps.md` (open-world streaming FSM monotonic transitions & cancellation, VRAM hysteresis, camera-relative LWC rebasing before GPU/physics broadphase, Layer-5 C-ABI opaque handles / POD layout / zero STL or exceptions across ABI boundaries).
  - `engine-builder/assets/verification-receipt.schema.json` (JSON schema for milestone verification receipts).
  - Stdlib Python verification script `engine-builder/scripts/verify_milestone.py` (profile-aware language-agnostic layer import lint across C/C++/Rust/Zig/C#, shader guard + optional `dxc`/`slangc`/`spirv-val` check without hardcoding Vulkan, runnable headless gate executor emitting JSON receipt) + TDD `engine-builder/scripts/test_verify_milestone.py`.
  - Behavioral and trigger-boundary evals in `engine-builder/evals/evals.json` and `engine-builder/evals/invocation-eval.json`.
- Update repository `README.md` and regenerate `site/` via `tools/wiki.py` (passing `tools/wiki.py --check`).
- Explicitly discard non-skill application bloat from `claude/friendly-cerf-kmhcqf`: `builder_ctl.py`, 84-file M0 C++ skeletons, inline blueprint code dumps, bespoke `asset_lint.py`/`asset_cooker.py`, and Vulkan-only hardcoded `verify.py`.
- **Out of scope:** Modifying `engine-architect/`, generating starter engine repositories, wrapping git/worktree commands, authoring BRDF math (`physically-based-rendering`), or authoring terrain/water algorithms (`gaia`).

## Capabilities

### New Capabilities

- `engine-builder`: Contract-first vertical-slice implementation of custom game engine milestones (2D indie through 2027 3D AAA), profile-aware failure-trap guidance, multi-language layer import checking, shader hygiene verification, and headless milestone gate execution with architectural escalation back to `engine-architect`.

### Modified Capabilities

## Impact

- New files under `engine-builder/` in the `skills` repository.
- Updates `README.md` skill table/layout and generated `site/` HTML pages via `tools/wiki.py`.
- Target quality bar before sign-off: independent blind skill review scoring **`>= 9.2/10`** with zero P0/P1 defects and full compliance with `AGENTS.md`.
