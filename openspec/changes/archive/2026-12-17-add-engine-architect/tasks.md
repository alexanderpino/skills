# Tasks

## 1. Contract Schema & Templates

- [x] 1.1 Create `engine-architect/assets/profile.schema.json` defining `.engine/profile.json` (`goal_lens`, `tier_anchor`, orthogonal `capabilities`, `stack`, `modules` with layer ranks & dependencies, `budgets`, `milestones` with runnable headless exit gates, and `adrs`) and validate JSON syntax with `python -m json.tool`
- [x] 1.2 Create `engine-architect/assets/adr-template.md` with context, decision, alternatives considered, invariant/budget impact, and explicit reversal exit ramp, and verify all required placeholders are documented

## 2. Deterministic Contract Validator & Host Probe (TDD)

- [x] 2.1 Write failing unit tests in `engine-architect/scripts/test_validate_contract.py` covering valid `T0`..`T3` + hybrid contracts, cyclic module DAGs, upward layer edges, missing budgets, contradictory capabilities (2D + meshlets/VSM, open-world without streaming, single-thread + fiber DAG, solo full-scope 2027 AAA under `ship_game` without ADR), missing runnable milestone gates, missing ADR files, and `--probe-host` output shape; confirm tests fail before implementation
- [x] 2.2 Implement stdlib-only `engine-architect/scripts/validate_contract.py` (~250–350 lines) supporting contract validation and `--probe-host`, and verify all tests in `test_validate_contract.py` pass

## 3. Focused Branch-Loaded References

- [x] 3.1 Author `engine-architect/references/capability-matrix.md` (`goal_lens`, `T0`–`T3` anchors, orthogonal capability toggles, concrete tier stack defaults + language/stack ADR exit ramps) and `engine-architect/references/invariants.md` (8 non-negotiable architectural laws, layer hierarchy, DOD/SOLID split, headless CI & editor seams) with zero uncompiled code dumps
- [x] 3.2 Author `engine-architect/references/2d-indie-patterns.md` and `engine-architect/references/2027-aaa-patterns.md` (including first-class open-world asset streaming, bindless/VisBuffer/VSM/RTGI, temporal upscaling seam, PBR delegation to `physically-based-rendering`, and water/terrain delegation to `gaia`) and verify cross-references match `profile.schema.json`
- [x] 3.3 Author `engine-architect/references/feasibility-and-brownfield.md` (person-month pushback rules, build-vs-buy honesty check, brownfield repo audit evidence rules, ADR evolution workflow, and worked `T1`/hybrid/`T3` examples)

## 4. Core Skill Router, Evals & Repo Integration

- [x] 4.1 Author `engine-architect/SKILL.md` (~180–220 lines, imperative voice, third-person trigger description, 3 entry modes, stop gates, branch-loaded pointers to `references/*.md` and `scripts/validate_contract.py`) and verify its line count stays smaller than `references/*.md`
- [x] 4.2 Author `engine-architect/evals/evals.json` (greenfield `T1`, hybrid 2D rollback, solo `ship_game` AAA pushback, solo `engine_rd` 2027 slice, open-world + PBR/water seams, brownfield audit) and `engine-architect/evals/invocation-eval.json` (positive & negative triggers), and validate JSON schema against `tools/wiki.py` expectations
- [x] 4.3 Update `README.md` skill table/layout in the worktree and run `python tools/wiki.py` + `python tools/wiki.py --check` to verify `site/` regenerates cleanly with zero router-heavier-than-corpus warnings

## 5. Independent Blind Verification & Polish

- [x] 5.1 Run an independent blind review of the complete `engine-architect/` directory against a strict 10-point skill rubric (trigger clarity, progressive disclosure, opinionatedness & scope honesty, zero no-ops/duplication/code-dumps, checkable completion criteria, technical accuracy, eval quality), iterate on every finding until the score reaches `>= 9.0/10`, and re-run `test_validate_contract.py`, `validate_contract.py --probe-host`, and `tools/wiki.py --check`

## Workflow follow-up

- Proceed to formalize Skill #2 (`engine-builder`) as its own OpenSpec change after `engine-architect` passes review.
- Archive `add-engine-architect` and reconcile `game-engine-guru` archival branch only when requested by the user.
