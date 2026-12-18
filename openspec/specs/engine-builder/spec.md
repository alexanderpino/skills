# engine-builder Specification

## Purpose

Defines observable workflow, contract-driven milestone execution, implementation-trap guidance, verification tooling, and escalation behaviors for the `engine-builder` skill across custom 2D indie through 2027 3D AAA engines.

## Requirements

### Requirement: Model-invocable routing and negative scope boundaries
The `engine-builder` skill SHALL provide a concise frontmatter description targeting custom game engine milestone implementation and subsystem bugfixing, while excluding greenfield architectural pitching (`engine-architect`), Unity/Unreal/Godot gameplay scripting, BRDF math (`physically-based-rendering`), terrain/water algorithms (`gaia`), and non-game software.

#### Scenario: Implementing an agreed engine milestone triggers skill
- **WHEN** a developer asks to build `M0` or `M1` from an `.engine/` contract or implement an engine subsystem such as Reverse-Z HZB culling or a generational handle pool
- **THEN** `engine-builder` activates and runs its contract-first implementation loop

#### Scenario: Greenfield pitch without architecture is redirected
- **WHEN** a user asks to design or scope a brand-new engine from a rough game pitch with no `.engine/` contract
- **THEN** `engine-builder` declines to improvise unvetted engine code and redirects to `engine-architect`

#### Scenario: Off-the-shelf engine gameplay and sibling math domains stay excluded
- **WHEN** a request asks for Unity/Unreal/Godot gameplay scripting, BRDF derivation, or terrain/water fluid algorithms
- **THEN** `engine-builder` declines implementation and routes to the fitting sibling skill or answers directly

### Requirement: Contract-first intake and architectural escalation
The skill SHALL read `.engine/profile.json`, `architecture.md`, `roadmap.md`, and `adrs/` before modifying code, and halt to escalate via `engine-architect` whenever requested work violates declared invariants, budgets, or `non_goals`.

#### Scenario: Milestone requests undeclared capability or stack swap
- **WHEN** an implementation task requires enabling an unapproved capability (such as streaming, RTGI, or switching from Vulkan to wgpu) or adding a cross-layer shortcut
- **THEN** the skill stops coding, states the `.engine/` contract conflict, and routes back to `engine-architect` for an ADR update

#### Scenario: Host lacks declared toolchain
- **WHEN** host inspection reveals missing build or shader binaries required by `.engine/profile.json`
- **THEN** the skill reports the missing tools truthfully without faking passes or switching stacks silently

### Requirement: Vertical-slice Red-to-Green milestone loop
The skill SHALL implement one milestone (`M0..Mn`) at a time in repository order using fail-first tests (`Red -> Green -> Verify`) while preserving normal `git` control with the user and resolving brownfield M0 architectural debt before new features.

#### Scenario: Test-first execution per milestone
- **WHEN** implementing a module in `M1`
- **THEN** the skill writes or runs a failing headless test reproducing the milestone requirement before writing implementation code, then drives all checks green

#### Scenario: No git workflow takeover
- **WHEN** running build and test milestones
- **THEN** the skill never invokes custom git wrappers, branches automatically, commits, or weakens assertions (`--no-verify`, skipped tests) to force green builds

### Requirement: Branch-loaded failure traps and anti-training-data-gravity enforcement
The skill SHALL load only subsystem trap references matching `.engine/profile.json` capabilities across 2D indie through 2027 3D AAA, keep zero uncompiled starter skeletons or inline blueprint dumps, and reject legacy training-data defaults unless authorized by an `.engine/adrs/` ADR.

#### Scenario: Profile filters active reference traps
- **WHEN** building a `T1` 2D indie game with deterministic rollback and no 3D features
- **THEN** the skill loads `core-sim-traps.md` and the 2D sections of `rendering-2d-3d-traps.md` without loading 3D VisBuffer/VSM/LWC streaming documentation

#### Scenario: Legacy default appears without ADR
- **WHEN** generated or edited engine code attempts to introduce OpenGL/DX11, GLSL, standard `[0..1]` depth, raw `shared_ptr` hot-path entities, or `Bullet`/`std::mutex` hot paths without an accepted ADR
- **THEN** the skill rejects the legacy pattern in favor of the modern contract default

### Requirement: Profile-aware deterministic milestone verification
The skill SHALL provide `scripts/verify_milestone.py` to enforce language-agnostic module layer boundaries, check shader cross-compilation hygiene without hardcoding Vulkan, run the target milestone's `headless_gates`, and emit a structured JSON receipt matching `assets/verification-receipt.schema.json`.

#### Scenario: Profile-aware check skips inapplicable Vulkan/shader gates on 2D SDL_GPU projects
- **WHEN** `verify_milestone.py` runs on a 2D `SDL_GPU` contract with zero HLSL/Slang shaders
- **THEN** it checks module layer imports and runs `headless_gates` cleanly without failing over missing Vulkan SDK tools

#### Scenario: Undeclared cross-layer import or unguarded HLSL attribute fails deterministically
- **WHEN** source code introduces an upward layer import, Layer-6 editor import bypassing Layer-5 ABI, or an unguarded `[[vk::...]]` attribute in `.hlsl`
- **THEN** `verify_milestone.py` exits non-zero citing the offending file, line, and rule

### Requirement: Strict AGENTS.md compliance, evals, and >= 9.2/10 review bar
The skill SHALL obey all repository rules in `AGENTS.md`, keep `SKILL.md` shorter than `references/*.md`, ship passing `evals/*.json` and unit tests, pass `tools/wiki.py --check`, and score at least 9.2/10 on independent blind skill review.

#### Scenario: Independent blind review meets 9.2/10 threshold
- **WHEN** an independent reviewer audits `engine-builder/` against the skill rubric and `AGENTS.md`
- **THEN** the overall score reaches at least 9.2/10 with zero unresolved P0 or P1 defects
