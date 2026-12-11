# Review instructions: engine-architect + engine-builder

You are reviewing two agent skills that turn a game idea into a C++23 engine. `engine-architect` decides
what to build and writes a contract under `.engine/` plus a runnable M0 skeleton. `engine-builder` then
builds milestones M1..M_FINAL from 16 blueprints. The skills are instructions and scaffolds for another
agent, so a wrong sentence in a blueprint becomes a wrong engine.

Your job is to find defects that would make an agent following these files produce broken, unsafe or
contradictory code or decisions. Do not grade style or structure.

## 1. Rules that make the review count

1. **Read the content.** File names, sizes, line counts and folder layout are not evidence. A finding
   that does not quote the file is rejected.
2. **Every finding quotes its source**: path, line number and the exact text (one to three lines).
3. **Every finding states a failure**: concrete input or situation → what goes wrong. "Could be
   clearer", "consider adding" and "best practice" are not findings.
4. **Say what you ran.** If you can execute code, run the commands in §3 and paste the summary lines.
   If you cannot, write "read-only review, nothing executed" at the top. Do not describe results of
   commands you did not run.
5. **Do not trust `VERIFICATION_REPORT.md`.** It is the author's claim. Checking one of its claims is a
   valid finding if the claim is false.
6. **Do not re-report known open items** listed in `VERIFICATION_REPORT.md` §4 and §4.1, unless you
   show they are worse than described there (for example, a "minor" that actually breaks a build).
7. **If you run out of context, say so.** List what you read and what you did not. Partial coverage
   reported honestly beats full coverage claimed.

## 2. Answer these first (proof of reading)

Answer each with the value and the file:line where you found it. Do not guess; "not found" is fine.

1. The replay hash the M0 skeleton expects.
2. The exit code `architect_ctl.py init` returns in autonomous mode when the scope verdict is not
   `proceed`, and the flag that overrides it.
3. The five keys `verify.py` requires in `perf.json`.
4. The full condition on which `RollbackSession::add_input` rejects an input (networking blueprint).
5. The three DXC flags that pin the bindless descriptor heaps (HAL blueprint).
6. The three values of `content_residency`, and what decides between them.
7. The rule for when the frame graph emits a barrier although layout and access are unchanged.
8. What `asset_lint.py` AL001 measures the extent of: one primitive, or something else?

## 3. Commands (if you can execute)

Linux or macOS, Python ≥ 3.9, CMake ≥ 3.28, a C++23 compiler (GCC 13+ or Clang 18+). Run from the
repository root on branch `claude/friendly-cerf-kmhcqf`.

```bash
python3 validate_skills.py
```

```bash
python3 validate_skills.py --full
```

```bash
python3 -m unittest discover -s engine-architect/scripts/tests
```

```bash
python3 -m unittest discover -s engine-builder/scripts/tests
```

```bash
python3 engine-architect/assets/m0_skeleton/tools/validators/asset_lint.py --selftest
```

```bash
python3 engine-builder/assets/python/asset_cooker.py --selftest
```

End-to-end, in a scratch directory (never inside this repository):

```bash
python3 engine-architect/scripts/architect_ctl.py init --root /tmp/review-engine --prompt "2D bullet-hell shmup for PC, solo developer, 6 months"
```

`verify.py` needs a git repository with a commit, so commit the generated tree first:

```bash
cd /tmp/review-engine && git init -q && git add -A && git commit -qm "M0 skeleton"
```

```bash
python3 scripts/verify.py --milestone M0
```

Expected: seven gates (configure, build, unit, sanitizers, replay, asset_lint, visual) PASS.

If you have `dxc` or `slangc`, compile `engine-builder/assets/shaders/*` with the command lines given in
their header comments; nobody has done this yet, so any error there is a finding.

## 4. Where to look, highest risk first

1. **Code inside blueprints** (`engine-builder/references/blueprints/*.md`). Only the scaffolds under
   `assets/` are compiled by the validator; the inline C++, HLSL and Slang in blueprints are not.
   Extract a block, compile it, and test the edge cases its own text names (NaN, zero, empty, overflow,
   wrap-around, concurrent access). Priorities: `jobs-and-threading` (memory ordering),
   `networking-and-multiplayer` (rollback ring), `frame-graph-and-gpu-driven` (barriers, aliasing),
   `math-physics-and-determinism` (cross-platform determinism), `world-ecs-and-lwc` (large-world
   precision).
2. **Contracts that span files.** Each of these must agree exactly; check names, units and defaults:
   - brief schema (`*/assets/schemas/asset-request-brief.schema.json`) ↔ `builder_ctl.py brief` ↔
     `asset_lint.py --briefs` ↔ `assets-providers-and-cooker.md`;
   - `perf.json` written by `m0_skeleton/game/src/main.cpp` ↔ read by `scripts/verify.py` ↔
     `verification-profiling-and-ci.md`;
   - C ABI `engine-builder/assets/cpp/c_abi_bridge.h` ↔ `assets/csharp/EditorBridge.cs` ↔
     `gameplay-scripting-and-editor.md`;
   - `.engine/milestones.json` written by `architect_ctl.py` ↔ read by `builder_ctl.py` ↔
     `sprint-loop-protocol.md`;
   - catalog `reference-architecture.md` / pruning rules ↔ `architect_ctl.py prune`.
3. **The two CLIs** (`architect_ctl.py`, `builder_ctl.py`). Look for state corruption on failure,
   wrong exit codes, writes outside `--root`, and decisions that contradict the guides.
4. **The M0 skeleton** (`engine-architect/assets/m0_skeleton/`). It is copied into every new engine.
   Determinism (replay hash), sanitizer cleanliness, layering rules, hot-path allocation guard.
5. **Decision quality.** Pick two prompts of your own (one small 2D game, one large 3D or VR game), run
   or simulate `infer` and `prune`, and judge whether the kept/cut modules and the scope verdict are
   defensible. Under-scoping and over-scoping are both findings.

Out of scope: `game-engine-guru/` (legacy, kept as a parts bin), every other skill folder in this
repository, and wording or formatting.

## 5. Severity

- **critical**: an agent following the text produces a crash, undefined behaviour, data loss, a
  security hole, or a gate that passes when it should fail.
- **major**: wrong algorithm or contract mismatch that yields incorrect output or a build that fails;
  two files that instruct contradictory things.
- **minor**: wrong in an edge case with a cheap workaround, or a factual error with no build impact.

## 6. Output format

Start with: reviewer identity, date, "executed" or "read-only", and the list of files read in full.
Then the answers to §2. Then the findings, most severe first, one block each:

```text
ID:        R-001
Severity:  critical | major | minor
File:      engine-builder/references/blueprints/<file>.md:<line>
Quote:     "<exact text from the file>"
Failure:   <input or situation> -> <what goes wrong>
Evidence:  <command and its output, or the reasoning step by step if read-only>
Fix:       <smallest change that removes the failure>
Confidence: high | medium | low
```

End with:

- files and areas not covered, and why;
- whether any number in `VERIFICATION_REPORT.md` did not reproduce;
- an overall score out of 10, with the three findings that weigh most on it.
