# Milestone Loop & Escalation Protocol

## 1. Contract Intake (Before Any Edit)

Inspect `.engine/` in order before modifying source or build files:
1. `.engine/profile.json`: `capabilities`, `stack`, `budgets`, `modules` (`layer`, `depends_on`, `hot_path`), and target `milestones[*]`.
2. `.engine/architecture.md`: module ownership, allocator arenas, coordinate conventions, and sibling seams.
3. `.engine/roadmap.md`: delivery sequence and explicit `non_goals` per milestone.
4. `.engine/adrs/*.md`: accepted decisions and exit-ramp bounds.

When `.engine/profile.json` is absent, halt source edits and ask `engine-architect` to generate and validate the contract first.

## 2. Vertical-Slice Loop (`M0` -> `Mn`)

Execute one milestone at a time:
1. **Confirm host tools:** Verify required host build compilers (`cmake`, `clang++`, `rustc`, `zig`, `dotnet`) exist locally before writing build scripts and halt on missing build toolchains; optional cross-target shader binaries report `skipped_not_installed` unless `--require-shader-compilers` is passed.
2. **Brownfield `M0` first:** In `mode: "brownfield"` projects, break observed dependency cycles, upward layer edges, and hot-path allocations scheduled in `M0` before building new features.
3. **Red first:** Author or execute a failing headless test reproducing one deliverable in `milestones[M].headless_gates`, confirming it fails for the intended reason.
4. **Implement within bounds:** Build strictly `milestones[M].delivers_capabilities`, keeping `non_goals` untouched and maintaining `budgets.hot_path_allocs_per_frame == 0` in `hot_path: true` modules.
5. **Drive green cleanly:** Fix root causes and run `scripts/verify_milestone.py` (`references/verification-gates.md`, passing `--module-map` for root entrypoints such as `src/main.cpp`, `src/main.zig`, or `src/Program.cs`) until `verdict == "pass"`.

## 3. Escalation Triggers (-> `engine-architect`)

Halt coding and hand back to `engine-architect` whenever implementation requires:
- An unapproved capability, `non_goals` feature, or undeclared external dependency.
- An upward layer edge, cross-layer shortcut, or Layer-6 editor access bypassing Layer-5 C-ABI.
- Exceeding memory, VRAM, streaming I/O, or frame-time budgets in `profile.json`.
- Swapping `language`, `graphics_api`, or physics middleware for host compatibility.

Preserve `.engine/profile.json` intact rather than editing it silently to force a green check.

## 4. Build Hygiene

Build directly inside the repository's configured build directory (`build/`, `target/`, `zig-out/`) and remove temporary scratch outputs afterward. Leave git branching, commits, stashes, resets, and pushes strictly to the user, keeping every assertion and pre-commit check intact.
