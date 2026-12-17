# Design

## Context

See `proposal.md` for motivation and scope, and `specs/engine-builder/spec.md` for observable requirements.

Repo rules in `AGENTS.md` forbid starter repositories, inline uncompiled source listings, bloated git wrappers, and brittle patch-version pins, while requiring deterministic unit-tested scripts for checks LLMs are unreliable at, sharp triggers, sibling delegation, evals, and `tools/wiki.py --check`.

In the prior `claude/friendly-cerf-kmhcqf` draft, `engine-builder` suffered from four concrete failures:
1. `builder_ctl.py` wrapped git worktrees/branches and sprint JSON state poorly.
2. `assets/` shipped an entire 84-file M0 C++23 skeleton (`v0.9.3`/`v5.2.0` pins that break on host toolchain variance).
3. 16 x 450-line blueprint files embedded ~1,500 lines of uncompiled C++/HLSL code that produced real bugs (`SlotTable` missing `alive`, `CSCull` keeping `W <= 0`, `HzbIsOccluded` float32 truncation, `RollbackSession` stepping on failed save, `LagCompHistory` missing `t=0` & spawn/despawn, `quat_pack` `65535` + NaN UB, `pick_victim` NaN trap, `compute_layout` size-0 columns, `dxc -WX` unguarded `[[vk::...]]`).
4. `verify.py` hardcoded `--backend vulkan` + Vulkan `SYNC-HAZARD` canary, breaking every 2D and `SDL_GPU` project at M1.

## Goals / Non-Goals

**Goals:**
- Replace 450-line blueprint dumps with crisp, bug-tested **failure-trap & acceptance cards** (~60–110 lines each) that catch actual LLM bugs across 2D indie -> 2027 3D AAA without lecturing textbook theory.
- Keep `SKILL.md` ultra-lean (~70–95 lines, imperative, shorter than `references/`), strictly enforcing contract-first intake, Red->Green->Headless Gate, and architectural escalation back to `engine-architect`.
- Provide ONE profile-aware, stdlib Python verifier `scripts/verify_milestone.py` (with `test_verify_milestone.py`) covering C/C++, Rust, Zig, and C# module layering + HLSL/Slang shader guards + runnable `headless_gates` + receipt JSON.
- Achieve `>= 9.2/10` on independent blind review with zero P0/P1 defects.

**Non-Goals:**
- Providing starter skeletons, boilerplate CMake projects, or inline C++/HLSL class listings.
- Wrapping `git`, managing branches, or automating PRs/commits.
- Duplicating `engine-architect` scope decisions, `physically-based-rendering` BRDF math, or `gaia` fluid/terrain algorithms.

## Decisions

### 1. Compact Failure-Trap Cards Instead of 16 Blueprint Code Dumps
- **Choice:** Distill only high-leverage, non-obvious implementation bugs and invariants into 5 branch-loaded reference files (`milestone-loop.md`, `verification-gates.md`, `core-sim-traps.md`, `rendering-2d-3d-traps.md`, `streaming-editor-traps.md`). Express every trap as `(Symptom / LLM Bug -> Exact Invariant -> Headless Test Assertion)` — zero uncompiled C++/HLSL listings.
- **Alternative considered:** Fixing and shipping the 16 blueprint `.md` files and 84 C++ M0 files. Rejected because it violates `AGENTS.md`, anchors projects to C++23/Vulkan only, and creates a maintenance burden that rots quickly.

### 2. Profile-Aware Multi-Language `verify_milestone.py`
- **Choice:** `scripts/verify_milestone.py` reads `.engine/profile.json` and dynamically checks only what the project declares:
  - **Layer import guard (`--check-layers <src_root>`):** Maps top-level module folders (or explicit `--module-map`) under `<src_root>` to `profile.json`'s `modules` (`name`, `layer`, `depends_on`), parses `#include` (C/C++), `use`/`crate::` (Rust), `@import` (Zig), or `using` (C#) imports, and flags undeclared cross-module edges, upward layer dependencies, Layer-6 external editor imports of Layers `0..4`, and cross-module cycles.
  - **Shader guard (`--check-shaders <shader_dir>`):** Only runs when shaders exist or shader checks are requested; scans `.hlsl` for unguarded `[[vk::...]]` outside `#if defined(__spirv__)` (preventing `dxc -WX` DXIL failures!) and optionally invokes installed `dxc` (DXIL `-WX` + SPIR-V `-WX`), `slangc`, and `spirv-val` matching `stack.shader_language` & `stack.graphics_api` without ever hardcoding Vulkan when a project uses `sdl_gpu`, `wgpu`, or `dx12`.
  - **Headless gate runner (`--run-gates --milestone <id>`):** Executes every command in `milestones[M].headless_gates` (plus optional layer/shader checks), captures durations & exit codes, refuses skipped/empty gates, and emits JSON validated against `assets/verification-receipt.schema.json`.
- **Alternative considered:** Hardcoded C++/Vulkan `verify.py` + `builder_ctl.py` state wrapper. Fails for 2D/Rust/Zig/`SDL_GPU`/WebGPU engines and violates `AGENTS.md`.

### 3. Explicit Escalation & Anti-Training-Data-Gravity Contract
- **Choice:** `engine-builder` never silently alters `profile.json` or adds unapproved dependencies/capabilities. Any missing capability, layer-breaking hack, or stack pivot triggers an immediate **Escalation Stop** citing the broken assumption and handing back to `engine-architect`. Conversely, `engine-builder` rejects legacy defaults (`OpenGL`/`DX11`/`GLSL`, `[0..1]` depth, `shared_ptr` OOP hot paths, `Bullet`/`std::mutex` hot paths) unless an accepted ADR in `.engine/adrs/` explicitly authorizes them.

### 4. Artifact Layout & Context Budget
```text
engine-builder/
├── SKILL.md                             # ~75-95 lines: workflow router, intake/escalation/gate laws
├── references/
│   ├── milestone-loop.md                # Intake, Red->Green slice loop, brownfield M0, escalation, build hygiene
│   ├── verification-gates.md            # T0..T3 & multi-lang gate matrix + anti-gravity legacy rejections
│   ├── core-sim-traps.md                # Generational handles, arenas, fixed-step, ECS tags, fiber DAG, rollback, lag-comp, quats, audio
│   ├── rendering-2d-3d-traps.md         # 2D snap/sort/atlas + 3D Reverse-Z HZB, W<=0 cull, DXIL/SPIR-V guards, VisBuffer, VSM, MV + PBR/gaia seams
│   └── streaming-editor-traps.md        # Open-world FSM, async I/O cancel, VRAM hysteresis, LWC rebase, C-ABI POD/opaque-handle traps
├── assets/
│   └── verification-receipt.schema.json # Structured JSON receipt for milestone completion
├── scripts/
│   ├── verify_milestone.py              # Profile-aware layer lint, shader guard, gate runner (~280-360 lines stdlib)
│   └── test_verify_milestone.py         # Unit tests covering C++/Rust/Zig/C# layers, HLSL guards, profile-aware gates, receipts
└── evals/
    ├── evals.json                       # 7+ behavioral evals (T1, rollback, T3 VisBuffer/DXIL, Rust/wgpu, brownfield M0, escalation, legacy reject)
    └── invocation-eval.json             # 14+ trigger & negative exclusion cases
```

## Risks / Trade-offs

- **Directory-to-module mapping heuristic in multi-language repos:** Different repos name folders `src/core` vs `crates/engine_core` vs `modules/rhi`. -> Mitigation: Match normalized module names cleanly across common roots (`src/`, `modules/`, `crates/`, `packages/`) and support optional `--module-map <json>` override so non-standard layouts check deterministically without guessing.
- **Shader compiler absence on user CI or minimal 2D machines:** Running `dxc`/`slangc` unconditionally fails when not needed or not installed. -> Mitigation: Gate external shader compilation cleanly behind active 3D/shader capability + binary presence, reporting `"skipped_not_installed"` or `"not_applicable"` transparently in the receipt rather than crashing 2D C++ builds — while still enforcing static HLSL `#if defined(__spirv__)` guard checks whenever `.hlsl` files exist.
- **Drift between `engine-architect` `.engine/profile.json` and `engine-builder` verifier:** -> Mitigation: Align field names strictly (`goal_lens`, `capabilities`, `stack`, `modules`, `milestones`, `adrs`) with `engine-architect/assets/profile.schema.json` and test realistic `T0`–`T3` + hybrid fixtures in `test_verify_milestone.py`.
