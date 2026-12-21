# engine-architect Specification

## Purpose

Defines observable workflow, scoping, invariant enforcement, validation, and handoff behaviors for the `engine-architect` skill across modern 2D indie through 2027 3D AAA custom game engines.

## Requirements

### Requirement: Model-invocable routing and negative scope boundaries
The `engine-architect` skill SHALL provide a concise frontmatter trigger description for custom game engine architecture, feasibility assessment, scope pruning, brownfield auditing, and ADRs, while excluding gameplay scripting in Unity/Unreal/Godot and engine implementation work.

#### Scenario: Custom engine pitch triggers skill
- **WHEN** a user asks to architect a custom 2D or 3D game engine or game-tech stack
- **THEN** `engine-architect` activates and runs its architectural interrogation workflow

#### Scenario: Out-of-scope gameplay request does not load architecture workflow
- **WHEN** a user asks how to write gameplay scripts inside Unity, Unreal, or Godot, or asks textbook theory unrelated to engine design
- **THEN** `engine-architect` declines to emit an `.engine/` contract and answers or declines out-of-scope work cleanly

#### Scenario: Engine implementation work stays excluded
- **WHEN** `engine-architect` produces or updates an `.engine/` contract
- **THEN** it SHALL NOT write engine source code, shaders, or CMake/build implementations, deferring implementation to `engine-builder`

### Requirement: Goal lens and feasibility pushback
The skill SHALL classify every greenfield or re-scoped request under either the `ship_game` or `engine_rd` goal lens and evaluate team size and schedule against capability cost before committing to an architecture.

#### Scenario: Overscoped commercial game triggers pushback
- **WHEN** a solo developer under the `ship_game` lens requests an open-world 2027 3D AAA engine on a short schedule
- **THEN** the skill refuses to silently endorse the full scope, presents explicit feasibility costs, recommends pruning or a realistic tier, and notes off-the-shelf alternatives once if appropriate

#### Scenario: Solo R&D renderer vertical slice is permitted
- **WHEN** a developer under the `engine_rd` lens requests a focused 2027 3D AAA GPU-driven renderer or streaming R&D engine
- **THEN** the skill allows the deep target slice while aggressively pruning unrelated production subsystems such as multiplayer, full editors, or quest systems

### Requirement: Orthogonal capability scaling from 2D indie to 2027 3D AAA
The skill SHALL anchor profiles from minimal 2D (`T0`), modern 2D/2.5D (`T1`), modern 3D AA (`T2`), to 2027 3D AAA (`T3`) while allowing independent capability overrides across rendering, physics, determinism, networking, streaming, audio, and tooling.

#### Scenario: Hybrid profile combines 2D rendering with deterministic rollback netcode
- **WHEN** a user designs a 2D fighting or action game requiring rollback multiplayer
- **THEN** the skill composes `T1` 2D rendering and 2D physics with deterministic fixed-step simulation, snapshot serialization, and rollback capabilities without pulling in 3D subsystems

#### Scenario: Open-world 3D profile treats streaming as a first-class architectural subsystem
- **WHEN** a user specifies a large open-world 3D game
- **THEN** the architectural contract defines cell/chunk residency state, async I/O queues, mip/meshlet LOD residency, camera-relative large-world coordinates, and VRAM eviction budgets

### Requirement: Principled invariants with flexible stack exit ramps
The skill SHALL enforce core architectural invariants—strict one-way module DAG, DOD hot-path vs SOLID cold-path separation, fixed-step determinism, coordinate precision, zero hot-path heap allocations, headless testability seam, and editor separation—while supporting language and library choices via ADRs with explicit exit ramps.

#### Scenario: Non-default language or graphics API selected
- **WHEN** a project selects Rust/wgpu, Zig, C#, WebGPU, or a custom library instead of the default C++23 tier stack
- **THEN** the skill preserves all structural invariants and records the stack selection in an ADR containing explicit assumptions and trigger conditions for reversal

#### Scenario: Proposed dependency introduces a layer inversion or cycle
- **WHEN** a requested module dependency points upward in the layer hierarchy or forms a cycle
- **THEN** the skill rejects the edge and resolves it via callbacks, event queues, data handles, or a documented split

### Requirement: Sibling-skill delegation at architectural seams
The skill SHALL specify engine-side integration contracts and budgets for PBR pipelines, water/terrain simulation, and temporal/neural upscaling without duplicating domain algorithms owned by sibling skills.

#### Scenario: PBR rendering requested
- **WHEN** the target profile includes 3D PBR lighting and materials
- **THEN** `engine-architect` defines material table layouts, bindless routing, GBuffer/visibility encoding, and probe/HDR budgets while delegating BRDF/BSDF math, OpenPBR, and MaterialX details to `physically-based-rendering`

#### Scenario: Water or terrain requested
- **WHEN** the target profile includes terrain or water simulation
- **THEN** `engine-architect` defines render-graph pass placement, async-compute budget, buoyancy physics seams, and reflection buffers while delegating terrain and fluid algorithms to `gaia`

### Requirement: Three operational entry modes
The skill SHALL support Greenfield Architecture, Brownfield Repo Audit, and Architecture Evolution (ADR) modes, grounding brownfield findings strictly in observed repository evidence.

#### Scenario: Brownfield repository audit
- **WHEN** invoked on an existing engine repository
- **THEN** the skill inspects existing build manifests and source modules, reports the observed module DAG and technical debt accurately without fabricating missing subsystems, and emits a grounded `.engine/` contract

#### Scenario: Mid-project architectural evolution
- **WHEN** a developer requests an architectural change mid-build
- **THEN** the skill evaluates DAG, memory, and frame-budget impact, updates `.engine/profile.json` and affected docs if valid, and writes a numbered ADR under `.engine/adrs/`

### Requirement: Machine-validated contract and truthful host probing
The skill SHALL emit `.engine/` contracts (`profile.json`, `architecture.md`, `roadmap.md`, and `adrs/NNNN-*.md`) validated by `scripts/validate_contract.py`, and report real toolchain availability via `--probe-host`.

#### Scenario: Contract validator catches structural defects
- **WHEN** `validate_contract.py` runs on an `.engine/` contract containing cyclic modules, upward layer edges, contradictory 2D/3D capabilities, missing budgets, or milestones without runnable headless exit gates
- **THEN** it exits non-zero and prints each specific invariant violation

#### Scenario: Host toolchain probing reports observed binaries only
- **WHEN** `validate_contract.py --probe-host` executes
- **THEN** it probes the local environment for compilers, build systems, shader compilers, validation tools, and GPU runtimes and emits structured JSON reporting only actually observed tools and versions

### Requirement: Progressive disclosure, evals, and repository integration
The skill SHALL stay lean through progressive disclosure into branch-loaded references, avoid embedded uncompiled engine code dumps, pass `tools/wiki.py --check` with valid `evals/*.json`, and score at least 9.0/10 on independent skill review.

#### Scenario: Wiki survey and unit checks pass
- **WHEN** `test_validate_contract.py` and `tools/wiki.py --check` run after all updates
- **THEN** all unit tests pass, `SKILL.md` stays shorter than `references/*.md`, evals load cleanly, and `site/` is up to date

#### Scenario: Independent blind review meets quality threshold
- **WHEN** an independent reviewer evaluates `engine-architect` against the skill rubric
- **THEN** the overall score reaches at least 9.0/10 with zero unresolved blocking defects
