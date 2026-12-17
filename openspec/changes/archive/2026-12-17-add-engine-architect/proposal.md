# Proposal

## Why

The retired `game-engine-guru` skill read like a static textbook encyclopedia rather than an actionable engineering workflow, while the experimental `engine-architect` draft on `claude/friendly-cerf-kmhcqf` embedded 41k lines of application code, regex-guessing CLIs, duplicated schemas, and pre-written C++ skeletons that scored 7.0/10 on review. Introducing a lean, principled, flexible `engine-architect` skill gives coding agents genuine judgment—interrogating constraints, pushing back on infeasible scope, enforcing hard architectural invariants, and emitting a machine-validated `.engine/` contract—across everything from modern 2D indie games to 2027 3D AAA engines.

## What Changes

- Add Skill #1: `engine-architect/` as a compact, model-invocable, progressively disclosed skill with:
  - `engine-architect/SKILL.md` (lean workflow router, hard architectural invariants, entry modes, and completion gates; zero uncompiled inline code dumps).
  - 5 branch-loaded reference documents under `engine-architect/references/` covering the orthogonal capability matrix + language/stack ADR exit ramps, invariant laws, modern 2D/2.5D indie patterns, modern 3D AA -> 2027 3D AAA patterns (including open-world asset streaming and sibling-skill seams), and feasibility pushback + brownfield repo auditing.
  - `engine-architect/assets/profile.schema.json` (single source of truth for `.engine/profile.json`) and `engine-architect/assets/adr-template.md`.
  - Stdlib Python verification tooling `engine-architect/scripts/validate_contract.py` (mechanical DAG/layer/contradiction/coverage checks + `--probe-host`) and `engine-architect/scripts/test_validate_contract.py`.
  - Trigger and behavioral evals in `engine-architect/evals/evals.json` and `engine-architect/evals/invocation-eval.json`.
- Update repository skill index (`README.md`) and regenerate `site/` via `tools/wiki.py` (checked with `tools/wiki.py --check`).
- Explicitly discard non-skill application bloat from `claude/friendly-cerf-kmhcqf`: regex pitch inference CLIs (`architect_ctl.py`), git workflow wrappers (`builder_ctl.py`), 84-file M0 C++ skeletons, inline C++/HLSL code-dump blueprints, bespoke asset cookers/linters, and duplicated schema files.
- **Out of scope:** Skill #2 (`engine-builder`, handled in a subsequent change), writing engine implementation code, textbook BRDF math (delegated to `physically-based-rendering`), and terrain/water simulation algorithms (delegated to `gaia`).

## Capabilities

### New Capabilities

- `engine-architect`: Architectural interrogation, feasibility pushback, orthogonal capability scaling (2D indie through 2027 3D AAA), brownfield engine auditing, ADR authoring, and validated `.engine/` contract generation with sibling-skill delegation.

### Modified Capabilities

## Impact

- New files under `engine-architect/` in the `skills` repository.
- Updates `README.md` skill table/tree and generated `site/` HTML pages via `tools/wiki.py`.
- Target quality bar before implementation sign-off: independent blind skill review scoring `>= 9.0/10`.
