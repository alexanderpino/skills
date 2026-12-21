# Eval results

## 2026-12-21: with the skill vs no skill

Runner model: Claude Sonnet 5.5, one run per configuration (n=1). Each run
folder was prepared as `evals.json` says. The skill runner got the skill folder
without `evals/`; the no-skill runner got only the project folder and the bare
prompt, no skill text, expected output or expectations. A separate grader
(Claude Opus 5.5) graded the outputs blind, as labelled candidates per eval,
and ran the mechanical checks (`validate`, `lint`, a second `scaffold` on a
copy, diffs against the prepared folder).

| Eval | With skill | No skill | Main difference |
|---|---|---|---|
| 1 add a QA role (extend) | 7/7 | 6/7 | Both put the role in the spec. No skill had no generator, edited the generated tables by hand and left `lint` red; skill: spec rows, `scaffold`, `lint --allow-stubs` clean, second `scaffold` created 0, updated 0. |
| 2 check against the spec | 6/6 | 6/6 | Both found the three planted defects and changed nothing. Skill ran `lint`, offered `scaffold` for the drift and kept `coverage` observations apart. This eval does not separate the two; see below. |
| 3 "studio for software", no questions | 8/8 | 1/8 | No skill built a generic six-agent setup with its own CLI. Skill asked the four frame questions with proposed answers and wrote only the spec skeleton. |
| 4 adopt a cookbook repo | 7/8 | 2/8 | No skill wrote `studio/spec.md` and role stubs by hand, appended to the user's `CLAUDE.md` and never noticed it lacks `@AGENTS.md`. Skill: valid spec, `CLAUDE.md` untouched, missing import reported, idempotent scaffold; it failed by making `build` (a Makefile output, not a folder) an area. |
| **Total** | **28/29** | **15/29** | |

Follow-ups from this run:
- Eval 3, first run with the skill: 0/8. It built a 31-role studio on its own
  assumptions, because step 1 said only "ask the frame questions before
  building". Step 1 now says to ask in one message with proposed answers and
  stop, and that "don't ask me questions" does not waive it. The 8/8 above is
  the re-run with that text.
- Eval 1 and 2, first no-skill runs: both found the skill's script in a
  neighbouring folder and ran it, so they were not no-skill runs. They were
  re-run with the runner restricted to the project folder; the table shows the
  re-runs.
- Eval 4: `references/intake.md` now says a folder a command only writes to is
  not an area. Not re-run.
- Eval 2 does not discriminate at n=1: a careful agent finds the planted
  defects by reading. A harder fixture (drift inside a long generated table, a
  rule glob matching no file) would.
- `invocation-eval.json` was not run.
