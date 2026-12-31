# Results

2026-12-30, Claude Code 2.1.358, model `sonnet`, one run per cell. Passed expectations, graded by reading the replies,
the config and the git status.

| Eval | With the skill | Without it | What was missing without it |
|---|---|---|---|
| 1 detect and ask | 5 of 5 | 2 of 5 | no question about who approves plans or how many items may be open; it proposed to build by hand |
| 2 set up without starting | 6 of 6 | 4 of 6 | it found an older copy of this skill on the machine and used that; that copy has no limit on open items, and its `check` did not run |
| 3 what now | 3 of 3 | 2 of 3 | no command to record the person's verdict |

The runs of eval 2 showed that `check` passes while a validator cannot run. `SKILL.md` step 4 was changed after that; the
runs above are from before the change.
