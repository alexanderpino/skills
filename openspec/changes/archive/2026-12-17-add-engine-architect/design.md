# Design

## Context

See `proposal.md` for motivation and scope boundaries, and `specs/engine-architect/spec.md` for behavioral requirements.

In this repository (`skills`), each skill is a self-contained unpacked directory inspected by `tools/wiki.py`. `tools/wiki.py` parses YAML frontmatter (`name`, `description`), counts `references/*.md`, `scripts/*.py`, and `evals/*.json` entries, and warns if the router (`SKILL.md`) is heavier than its reference corpus. Furthermore, past reviews of `game-engine-guru` and the `claude/friendly-cerf-kmhcqf` draft revealed three primary failure modes:
1. Embedding encyclopedia prose or uncompiled engine code dumps inside reference files produces subtle bugs and stale tool assumptions.
2. Replacing agent judgment with a regex-based Python classifier (`architect_ctl.py`) misclassifies pitches badly (e.g., routing a 2D pixel-art solo game to a 3D AA multi-module tier).
3. Over-rigid tiers break hybrid profiles such as 2D + deterministic rollback netcode or solo 2027 AAA renderer R&D slices.

## Goals / Non-Goals

**Goals:**
- Keep `SKILL.md` lean (~180–220 lines), written in imperative form with crisp branch triggers and progressive disclosure pointers.
- Enforce hard architectural invariants uniformly across `T0`–`T3` while keeping language and library choices flexible via ADRs with explicit exit ramps.
- Use Python tooling strictly for deterministic checks (`validate_contract.py` + `--probe-host`), never for regex pitch classification.
- Verify everything mechanically via `unittest` and `tools/wiki.py --check`, plus an independent blind critic review scoring `>= 9.0/10`.

**Non-Goals:**
- Implementing Skill #2 (`engine-builder`) or shipping C++/HLSL engine starter code in this change.
- Maintaining bespoke asset cookers, linters, or git CLI wrappers.
- Replicating `physically-based-rendering` math or `gaia` terrain/water algorithms.

## Decisions

### 1. Opinionation Model: Principled Invariants + Flexible Stack Exit Ramps
- **Choice:** Enforce hard architectural laws regardless of scale (one-way module DAG, DOD hot-path vs SOLID cold-path split, fixed-step simulation determinism, coordinate precision / Reverse-Z / camera-relative LWC, zero hot-path heap allocations, headless CI testability seam, editor separation) and pair them with concrete tier-scaled defaults (C++23 + SDL_GPU / Vulkan / DX12 / Slang + Box2D / Jolt). Any non-default language (Rust/wgpu, Zig, C#, WebGPU) or custom middleware is first-class when justified in an `.engine/adrs/NNNN-*.md` record containing an explicit exit ramp.
- **Alternative considered:** Hardcoding a single golden stack (C++23/Vulkan/Jolt only) or staying completely neutral. Fixed-stack rejects valid Rust/2D/web projects; full neutrality collapses into generic LLM advice.

### 2. Orthogonal Dial System instead of Rigid Tier Buckets
- **Choice:** Model every project using two orthogonal axes in `.engine/profile.json`:
  - `goal_lens`: `ship_game` (schedule-constrained scope pruning and build-vs-buy honesty) vs `engine_rd` (deep subsystem vertical slice permitted solo, unrelated production subsystems pruned).
  - `tier_anchor` (`T0_minimal_2d`, `T1_modern_2d`, `T2_modern_3d_aa`, `T3_2027_3d_aaa`) + explicit `capabilities` toggles (`render`, `lighting_shadows`, `materials`, `physics`, `world_scale`, `streaming`, `simulation`, `networking`, `audio`, `scripting`, `editor`, `upscaling`).
- **Alternative considered:** Monolithic tier enum only. Fails for solo 2D rollback fighters and solo 2027 AAA renderer slices.

### 3. First-Class 2027 AAA & Open-World Seams without Encyclopedia Bloat
- **Choice:** Represent open-world streaming (cell/chunk FSM, async I/O queue, mip/meshlet LOD residency, camera-relative LWC origin rebasing, VRAM eviction budgets), bindless/VisBuffer/VSM/RTGI/upscaling, and job DAGs strictly as **architectural seams, invariants, failure traps, and frame/memory budgets**. Delegate math/algorithm depth at explicit seams:
  - PBR math/MaterialX/OpenPBR -> `physically-based-rendering`
  - Water/fluid & terrain simulation algorithms -> `gaia`
- **Alternative considered:** Writing 400-line blueprint files with inline HLSL/C++ code dumps. Rejected because uncompiled inline code proved to be the highest defect source in prior review.

### 4. Contract Format & Minimal Validator (`scripts/validate_contract.py`)
- **Choice:** Store the durable handoff in `.engine/`:
  - `profile.json` (validated against `assets/profile.schema.json`)
  - `architecture.md` (human-readable laws, module responsibilities, data ownership, seam contracts)
  - `roadmap.md` (vertical-slice milestones M0..Mn with runnable headless exit gates)
  - `adrs/NNNN-*.md` (from `assets/adr-template.md`)
- `validate_contract.py` uses Python 3 stdlib only (~250–350 lines) to validate:
  - Required keys and types matching `assets/profile.schema.json`.
  - Module layer ranks (`0..N`) strictly non-increasing along dependency edges (no upward edges, no self-loops, no cycles via DFS).
  - Contradiction rules (e.g., `2d` render dimension incompatible with `meshlets` / `vsm` / `rtgi`; `open_world` world_scale requires enabled `streaming` module and VRAM residency budget; `single_thread` threading incompatible with `fiber_dag`; `ship_game` + solo + `T3_2027_3d_aaa` full scope requires an explicit scope-acknowledgement ADR or feasibility reduction).
  - Every enabled capability maps to >= 1 module and >= 1 milestone; every milestone declares >= 1 runnable headless verification gate command/assertion; all referenced ADR IDs exist.
  - `--probe-host` inspects host binaries (`cmake`, `ninja`, `clang++`, `cl`, `rustc`, `zig`, `dotnet`, `dxc`, `slangc`, `spirv-val`, `vulkaninfo`, `python`) without fabricating missing tools or hardcoding machine paths.
- **Alternative considered:** Pure Markdown contract with zero script validation, or shipping a regex classifier CLI. Pure Markdown allows silent DAG cycles and forgotten gates; regex guessing performs worse than the LLM.

### 5. Artifact Layout & Context Budget
```text
engine-architect/
├── SKILL.md                           # ~180-220 lines
├── references/
│   ├── capability-matrix.md           # T0..T3 anchors, orthogonal capabilities, stack defaults + ADR ramps
│   ├── invariants.md                  # 8 core laws, layer hierarchy, DOD/SOLID split, headless & editor seams
│   ├── 2d-indie-patterns.md           # Modern 2D/2.5D indie architectures, pixel/SDF/2D lighting, Box2D, rollback
│   ├── 2027-aaa-patterns.md           # Bindless, VisBuffer/meshlets, VSM, RTGI, streaming/LWC, PBR/water/upscaling seams
│   └── feasibility-and-brownfield.md  # Scope pushback rules, cost tables, brownfield repo audit protocol, worked examples
├── assets/
│   ├── profile.schema.json
│   └── adr-template.md
├── scripts/
│   ├── validate_contract.py
│   └── test_validate_contract.py
└── evals/
    ├── evals.json
    └── invocation-eval.json
```

## Risks / Trade-offs

- **Over-constraining exotic custom engines (e.g., voxel software raytracers or fantasy consoles)** -> Mitigation: Allow custom capabilities and language/stack overrides via documented ADRs as long as layer acyclicity, determinism, memory discipline, and headless exit-gate invariants hold.
- **Drifting back into reference-encyclopedia length** -> Mitigation: Enforce lean line/prose budgets per file, ban uncompiled C++/shader code dumps in `engine-architect`, and verify via an independent blind critic scoring `>= 9.0/10` before sign-off.
- **Validator schema/doc drift** -> Mitigation: `assets/profile.schema.json` serves as the single field reference, tested directly by `scripts/test_validate_contract.py` against valid `T0`–`T3` fixtures and intentionally invalid edge cases.
