# Tasks

## 1. Receipt Schema & Contract Alignment

- [x] 1.1 Create `engine-builder/assets/verification-receipt.schema.json` defining structured milestone verification output (`milestone_id`, `verdict`, `layer_check`, `shader_check`, `headless_gates` with command/exit_code/duration_ms, `legacy_trap_check`) and validate JSON syntax with `python -m json.tool`

## 2. Profile-Aware Verifier & Unit Tests (TDD)

- [x] 2.1 Write failing unit tests in `engine-builder/scripts/test_verify_milestone.py` covering C/C++/Rust/Zig/C# cross-layer import violations and Layer-6 external editor ABI bypasses, HLSL unguarded `[[vk::...]]` detection vs guarded `#if defined(__spirv__)`, conditional shader check skipping on 2D `SDL_GPU` profiles without Vulkan SDKs, runnable `headless_gates` execution + failing gate exit code propagation, and verification receipt JSON conformance; confirm tests fail before implementation
- [x] 2.2 Implement stdlib-only `engine-builder/scripts/verify_milestone.py` (~280–360 lines) supporting `--check-layers`, `--check-shaders`, `--run-gates --milestone <id>`, and `--json` receipt emission, and verify all tests in `test_verify_milestone.py` pass

## 3. Compact Failure-Trap References

- [x] 3.1 Author `engine-builder/references/milestone-loop.md` (contract intake, vertical-slice Red->Green workflow, brownfield M0 debt resolution, escalation triggers back to `engine-architect`, and build hygiene without git wrapping) and `engine-builder/references/verification-gates.md` (profile-aware gate matrix across `T0`–`T3` and C++/Rust/Zig/C#, plus anti-training-data-gravity legacy rejections)
- [x] 3.2 Author `engine-builder/references/core-sim-traps.md` covering high-frequency implementation bugs in generational handle pools, allocators, fixed-step accumulators, ECS size-0 tags, fiber deques/false sharing, rollback abort on failed snapshot save, lag-comp bounds/spawns, smallest-three quat packing (`65534` + NaN), and voice eviction NaN-safe sort — with zero uncompiled code dumps
- [x] 3.3 Author `engine-builder/references/rendering-2d-3d-traps.md` and `engine-builder/references/streaming-editor-traps.md` covering 2D snap/sort/atlas traps, 3D Reverse-Z `[1..0]` + `min(2x2)` HZB + NPOT edge rounding, `W <= 0` frustum cull bug, Phase 1/2 occlusion, `#if defined(__spirv__)` DXIL/SPIR-V guards, bindless deferred deletion, VSM dirty vs static pages, render-res dilated motion vectors, open-world streaming FSM cancellation & VRAM hysteresis, LWC rebasing, C-ABI POD boundaries, and explicit seams to `physically-based-rendering` & `gaia`

## 4. Core Skill Router, Evals & Repo Integration

- [x] 4.1 Author `engine-builder/SKILL.md` (~70–95 lines, imperative voice, third-person trigger description, contract-first intake, escalation gate, branch-loaded pointers to `references/*.md` and `scripts/verify_milestone.py`) and verify its line count stays smaller than `references/*.md`
- [x] 4.2 Author `engine-builder/evals/evals.json` (`T1` 2D milestone, hybrid 2D rollback traps, `T3` VisBuffer/HZB/DXIL shader guard milestone, Rust/wgpu milestone, brownfield M0 cycle cleanup, architectural escalation to `engine-architect`, legacy default rejection) and `engine-builder/evals/invocation-eval.json` (positive, negative, and invoked out-of-scope refusal cases), and validate JSON syntax
- [x] 4.3 Update `README.md` skill table/layout in the worktree and run `python tools/wiki.py` + `python tools/wiki.py --check` to verify `site/` regenerates cleanly with zero router-heavier-than-corpus warnings

## 5. Independent Blind Verification to >= 9.2/10

- [x] 5.1 Run an independent blind review of `engine-builder/` against `AGENTS.md` and the 8-point skill rubric (target `>= 9.2/10`, zero P0/P1 defects), iterate on every finding until `>= 9.2/10` is verified in a fresh blind pass, and re-run `test_verify_milestone.py` and `tools/wiki.py --check`

## Workflow follow-up

- Archive `add-engine-builder` after review passes `>= 9.2/10`.
- Reconcile/merge `chore/archive-game-engine-guru`, `feat/engine-architect`, and `feat/engine-builder` only when requested by the user.
