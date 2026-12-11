# Brown-field adoption

Adoption puts an existing engine or game repository under the `.engine/` contract **without modifying
its source**. The existing architecture is the baseline; improvement happens later, milestone by
milestone, behind characterization tests and a ratchet that only lets debt go down.

## 1. Flow

```
python3 scripts/architect_ctl.py probe-host --root . --compile-check
python3 scripts/architect_ctl.py discover-host --root .
python3 scripts/architect_ctl.py discover-providers --root . --mcp-manifest .engine/mcp-tools.json
python3 scripts/architect_ctl.py adopt --root . --prompt "<what the game is>" [--name N] [--genre ID]
python3 scripts/architect_ctl.py validate --root .
```

`adopt` writes:
- `.engine/brownfield-scan.json`: every signal in §2 with file evidence.
- `.engine/profile.json`: `origin: brownfield`, axes inferred from the prompt
  (`references/genre-inference-matrix.md`) **and** from what the code already does, plus the
  `brownfield` block `{scan_file, baseline, ratchet: true, protected_paths}`.
- The adoption ADR "Adopt existing architecture as baseline" (§3).
- `.engine/milestones.json` starting with **M0 = "Adoption harness"**, `.engine/progress.md`, and the
  gate runner script (§5).

It never copies the M0 skeleton over existing code. Then build M0 (§5), `record-m0`, hand off to
engine-builder.

## 2. Scan signals

| signal | detected from | lands in |
| --- | --- | --- |
| build system | `CMakeLists.txt`, `premake5.lua`, `meson.build`, `*.sln`/`*.vcxproj`, `BUILD`/`MODULE.bazel` | scan; non-CMake ⇒ host `build_cmd` drives the gates |
| C++ standard | `CMAKE_CXX_STANDARD`, `cxx_std_NN`, `-std=`, `/std:` | scan; < 23 ⇒ ADR before any C++23 use |
| dependencies | `vcpkg.json`, `conanfile.txt`/`conanfile.py`, `.gitmodules`, `FetchContent_Declare` | scan, protected paths |
| third-party libs | include fingerprints (`<SDL3/SDL.h>`, `<entt/entt.hpp>`, `<flecs.h>`, `<Jolt/Jolt.h>`, `<box2d/box2d.h>`, `"miniaudio.h"`, `<imgui.h>`, `<vulkan/vulkan.h>`, `<d3d12.h>`) | `profile.subsystems` choices, inherited |
| tests | test directories | scan; none ⇒ M0 adds characterization tests; failing count measured by `--bless ratchet` |
| platform `#ifdef` leaks | `_WIN32`, `__linux__`, `__APPLE__`, `__ANDROID__`, `_MSC_VER`, `__clang__`, `__GNUC__`, `_M_X64`, `__x86_64__`, `__aarch64__` outside platform directories | baseline `platform_ifdef_leaks` |
| layering violations | includes from a lower module into a higher one (`tools/validators/layering_lint.py` rules) | baseline `layering_violations` |
| warning flags | `-Wall -Wextra -Werror`, `/W4 /WX`, absence of them | scan; warning count measured from the build log by `--bless ratchet` |
| sanitizer suppressions | suppression files and `no_sanitize` attributes | measured by `--bless ratchet` |
| host framework | `.engine/host-conventions.json` | `build_cmd`, `test_cmd`, ADR dir, policies |

Static scan counts (leaks, upward includes) are a draft. The measured baseline (§5) replaces them.

## 3. Inherited ADRs

- ADR directory and numbering follow the host (`config.adr_dir`, `config.adr_glob`); otherwise
  `.engine/adr/`.
- The adoption ADR takes the **next free number** across the host ADR directory and `.engine/adr/`
  (ADR-0001 only in a repo with no ADRs). It lists each decision the scan proved (include fingerprint)
  as `Accepted (inherited)`, and every other subsystem as a *Proposed default* to be adopted later with
  `new-adr`. Every `profile.subsystems.<x>.adr` points at the adoption ADR.
- Existing host ADRs are authoritative: the adoption ADR counts and references them; they are never
  copied, renumbered or edited. If a host ADR already decided a subsystem, name its id in the adoption
  ADR's inherited row by hand-review before M0 closes.
- Changing an inherited decision later is a new ADR that supersedes it, written through `extend`.

## 4. Protected paths

`profile.brownfield.protected_paths` is read-only for both skills. `adopt` seeds it with the top-level
vendored directories (`third_party`, `thirdparty`, `3rdparty`, `external`, `extern`, `vendor`, `deps`),
`.claude/` when present, and every host instruction file. Add submodule paths, generated-code directories
and paths host rules mark read-only by ADR; never remove an entry without one.

## 5. M0 = Adoption harness

Deliverables:
1. The gate runner, copied by `adopt` to `scripts/verify.py`, or to `engine_verify.py` in the same directory when the
   host already owns `scripts/verify.py` (never overwritten; every `headless_check_cmd` names the path
   used). It wraps the host's `build_cmd` / `test_cmd` when present, else the repo's CMake presets.
2. **Characterization tests first**: pin current behaviour before anything changes. Golden-master the
   observable outputs: sim state hash after N ticks with a fixed seed, a headless capture if the renderer
   supports one, serialized save files, log lines that encode rules. They must pass on the unmodified
   tree, under `tests/integration/` or the host's `test_root`.
3. **Ratchet baseline, measured**:
   `python3 scripts/verify.py --milestone M0 --bless ratchet` counts warnings (from the build log),
   platform-`#ifdef` leaks, layering violations, failing tests and sanitizer suppressions on the
   unmodified tree and records them as `profile.brownfield.baseline`. Until then the baseline holds the
   scan's static counts (leaks, upward includes) and 0 for warnings, failing tests and suppressions, which
   would make the first honest measurement fail. Never bless on a tree that has your edits in it.
4. Gates (as `adopt` writes them): `configure`, `build`, `unit`, `ratchet`. Later milestones add
   `sanitizers` and (determinism ≠ `none`) `replay`, each with `ratchet`.
5. `python3 scripts/verify.py --milestone M0` green ⇒
   `python3 scripts/architect_ctl.py record-m0 --root .` (`--commit-approved` only after the human
   approved, when `commit_policy` is `ask`).

## 6. Ratchet rules

- Every baseline count may only go **down**; a milestone whose run is above any count fails `ratchet`.
- New and touched targets compile with full `-Werror`/`/WX`; legacy targets keep their flags.
- A lower count is the new floor only after a deliberate re-bless recorded in `.engine/progress.md`.
- Never raise a baseline to make a gate pass. Raising it needs an ADR naming the reason and an expiry.

## 7. Strangler seams

Each improvement milestone: new interface beside the old one → route callers one at a time → delete the
old path → the counts drop. Examples: move an OS `#ifdef` behind an `engine/platform/` function (leak
count −1 per site); put a new allocator behind the tagged `IAllocator` seam beside the global one; route
input through the action/context seam before deleting direct key polling. One seam per milestone,
characterization tests green at every step.

## 8. What `adopt` never does

- Modify, move, rename or reformat any existing file; copy the skeleton over code; switch build system.
- Edit host instruction files, `.claude/`, hooks, or existing ADRs; duplicate an ADR number.
- Delete or rewrite failing tests to improve the baseline.
- Commit on its own, or against a host `ask` policy.
- Touch an existing contract on re-run: with `.engine/profile.json` present, `adopt` regenerates
  `brownfield-scan.json`, host conventions, host capabilities and content providers only; profile,
  milestones, ADRs and the baseline stay as they are.
