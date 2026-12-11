# Brown-field execution

Applies when `.engine/profile.json` has `origin: brownfield`. The repository already ships code that
someone depends on. The job is to move it toward the profile without breaking what works, one milestone
at a time, and to leave every count better or equal.

## 1. What adoption already did (read, do not redo)

`engine-architect` `adopt` scanned the repo without modifying source and wrote:

| Artifact | Use it for |
| --- | --- |
| `.engine/brownfield-scan.json` (`profile.brownfield.scan_file`) | build system, C++ standard, dependencies, test dirs, `#ifdef` leak sites, upward includes, warning flags |
| `profile.brownfield.baseline` | the five ratchet counts: `warnings`, `platform_ifdef_leaks`, `layering_violations`, `failing_tests`, `sanitizer_suppressions` |
| `profile.brownfield.protected_paths` | read-only paths |
| ADR-0001 "Adopt existing architecture as baseline" + inherited ADRs (`Accepted (inherited)`) | binding decisions you may not quietly reverse |
| M0 "Adoption harness" | characterization tests + `scripts/verify.py` wrapping the existing build + baseline ratchet |

No skeleton is copied over existing code. If M0 is not `done`, it is the only milestone you may work on.

## 2. Map milestones onto the existing module map

1. Read the scan's module list and the host `code_root` / `test_root` (from `.engine/host-conventions.json`
   when present).
2. For each `module_paths` entry from `builder_ctl.py next`, find the existing directory that already owns
   that responsibility. Existing owner found → extend it in place, in its style. None → create the
   blueprint's path (`engine/<module>/{include,src}`) beside the old code.
3. Map layers by dependency, not by folder name: a directory is `engine_pal` only if it includes nothing
   above it. Record the mapping in the first `progress.md` line of the sprint.
4. Two existing directories own one responsibility → do not merge them in a feature milestone. Note it;
   a consolidation is its own milestone via **invoke `engine-architect`** `extend`.

## 3. Characterization test first

Before changing any legacy behaviour:

1. Write a test that pins what the code does **today**, including behaviour that looks wrong. Label it
   `unit` (or `integration` when it needs IO) and name it `characterization_<area>_<behaviour>`.
2. Feed it real inputs: a recorded replay, a captured asset, a logged packet. For opaque outputs, pin a hash
   or a golden image with its tolerance in `tests/golden/thresholds.json`.
3. Run it green against the unmodified code and commit it inside the milestone's changeset.
4. Then change the code. A characterization test that breaks means behaviour changed: either the change
   was intended (update the test in the same commit, say why in the message) or it is a regression (fix the
   code).
5. A suspected bug in legacy behaviour → keep the characterization test as is, log the suspicion with
   `builder_ctl.py log`, and fix it only when the milestone deliverable requires it.

## 4. Strangler seams

Replace a legacy subsystem in three separable steps, each green on its own:

| Step | Change | Gate evidence |
| --- | --- | --- |
| 1 seam | new interface beside the old one; old implementation adapted behind it | characterization tests unchanged and green |
| 2 route | move callers to the interface one group at a time; new implementation behind a build or runtime switch | replay/visual identical, or a reviewed and explained bless |
| 3 delete | remove the old implementation and the switch once no caller remains | ratchet counts drop or stay equal |

Never delete legacy code in the same commit that introduces its replacement. Never leave a switch with
no owner: the milestone that adds it lists its removal as a deliverable or as a follow-up milestone.

## 5. The ratchet

- The `ratchet` gate compares current counts with `profile.brownfield.baseline`; any count above baseline
  fails the milestone, even when your change did not add it (find it, fix it, or record-fail with that
  reason).
- Counts only go down. When a milestone lowers a count, put the new numbers in the evidence `notes` and the
  sprint's `progress.md` lines. The builder never edits `profile.json`: tightening the baseline is a contract
  update through **invoke `engine-architect`**.
- New and touched CMake targets build with full `-Werror` / `/WX` and the profile's warning set, even when
  legacy targets cannot yet. "Touched" means any source file of the target changed in this milestone.
- A touched target with pre-existing warnings: fix them in that target, in a separate commit inside the
  milestone, before the functional change.
- New sanitizer suppressions count against the ratchet and need an owner, a reason and an expiry next to them.

## 6. Diff discipline

- Never reformat untouched files or untouched lines. No repo-wide formatter runs, include re-sorts, header
  renames or whitespace sweeps inside a feature milestone.
- Follow the repository's existing conventions (naming, error style, include style, test framework, file
  layout) unless an ADR changes them. The skill's templates in `assets/cpp/` adapt to the host style, not
  the other way round.
- `protected_paths` are read-only. Need a change there → stop and **invoke `engine-architect`** `extend`;
  never edit, move, or generate into them.
- Vendored third-party code is protected by default even when not listed: wrap it, do not patch it.
- Legacy platform `#ifdef`s outside `engine/platform/` are counted, not hunted: move one only when the
  milestone touches that file, through a capability flag from the platform layer, and the leak count drops.

## 7. Wrapped host commands

Brown-field `scripts/verify.py` wraps the host's own build and test commands (`config.build_cmd`,
`config.test_cmd`). Keep them working:

- Do not rename or remove existing CMake targets, presets, test labels or test executables that the host
  commands, CI or developers rely on. Add new ones beside them.
- New tests go where the host puts tests (module-local or `test_root`) and must be picked up by the host
  test command without extra flags.
- A host test that already fails is in `failing_tests` baseline; do not delete or disable it to lower the
  count. Fix it or leave it.

## 8. Failure modes

| Symptom | Cause | Action |
| --- | --- | --- |
| characterization test flaky | hidden non-determinism (time, thread order, uninitialised memory) | make the legacy input deterministic (seed, fixed clock) in the test harness, not by editing legacy code |
| ratchet fails on untouched code | baseline drift on main | report with counts; do not suppress |
| legacy code blocks a gate (ASAN report in old code) | pre-existing defect | fix minimally with a characterization test, or record-fail with the report as reason |
| the existing design contradicts the blueprint | inherited ADR | the ADR wins; escalation is `engine-architect`'s call |
