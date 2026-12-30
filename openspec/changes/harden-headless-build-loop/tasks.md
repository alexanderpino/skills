# Tasks

Every behaviour starts with a test that fails for the right reason. Tests use fake agents and temporary git repositories; none calls a model or the network; checks with a real model are named as done by hand.

## 1. Import

- [x] 1.1 Wait until the clarified rule 5 is on `main`; verify that the linter accepts modules without `--help` beside an entry point
- [x] 1.2 Import the present files unchanged into `headless-build-loop/` in one commit; verify with a file-by-file hash comparison against the source
- [x] 1.3 Pin PyYAML in the script header; verify that `uv run --script headless-build-loop/scripts/autoloop.py` runs `--help`, `init` and `check` with a Python that lacks PyYAML

## 2. Processes on every system

- [x] 2.1 Test and fix command splitting and starting: Windows paths, a `.cmd` launcher, refused shell characters, the builder's rules by file, unsafe item names, framework commands without a shell; verify that the OpenSpec self-test which fails today passes on Windows
- [x] 2.2 Send output to files; verify with a validator that leaves a sleeping helper and still passes at once
- [x] 2.3 End the whole process tree on a timeout and when the loop stops: first a trial of the job object, then the test with a sleeping grandchild; verify that it is gone within 10 seconds on Windows and in a Linux container
- [x] 2.4 Detect machine sleep from heartbeat gaps; verify with an injected clock that a 4-hour gap does not use up a 60-minute limit

## 3. State and failures

- [x] 3.1 Write the function that picks the next step from the table in design D2; verify with a table test over every step and outcome, including prepare, revise, reject, park, loop tasks, person tasks, a moved base, integrate with and without its setting, an item already ticked, a fix without changes, the limit for fix rounds and the end of a run
- [x] 3.2 Save `in_flight` around each step, end a surviving agent at restart, and add the run lock; verify by killing the loop in each step that exists so far, and with a lock left behind
- [x] 3.3 Sort failures into wait, person and work, wait per provider, and stop on low disk space; read the inbox while waiting, and limit open items; verify an approval during a wait, the limit with done and parked items, with recorded output for each class, no connection, a recovered connection followed by a turn limit, a limit for one model, a reset time in the past, a weekly limit and an injected clock

## 4. Workspace

- [x] 4.1 Create a worktree and branch per item, with a configurable root and branch name, with setup commands, the check that the plan is in the starting commit, and the refusal without git; verify that an untidy checkout is unchanged after a run, a project's own folder convention, and two items with one branch name
- [x] 4.2 Commit after a passed check with files staged by name and the step trailer, and move strays aside before the final checks; verify the stray over two rounds, the file made by setup, a restored tracked file, a source file that git ignores, the generated and protected file, the refusing hook, a file name with spaces and non-ASCII characters, and a kill between commit and save
- [x] 4.3 Start dependent items from an unmerged dependency and recognise merges; verify one, two separate and two nested branches, a squash merge, one after which the base changed the same lines, one with repeated lines, one that was reverted, a stack on a squashed dependency, a deleted branch and `integrated`
- [x] 4.4 Finalize with one or more commands, their own paths, the validators marked for it and one commit; verify a kill between two commands and between `openspec archive` and the commit, a failing validator followed by a retry, and a command that touches code
- [x] 4.5 Clean up what the loop made, as in design D11: temporary folders, worktrees, logs and pending removals, and add `clean`; verify a failed step, a kill during a removal, a file in use, a setup file, a submodule, a link and a Windows junction, a parked item with and without changes, one that is kept until the merge, one that waits for the person, and that nothing outside the loop's own folders is touched
- [x] 4.6 Bring a corrected plan into a parked item on `--retry`, and give `--fresh` a new branch; verify a retry without a new plan, a plan changed in two places, kept and dropped ticks, the voided approval, and an unchanged old branch
- [x] 4.7 Run the project's cleanup commands with the project and item names, and warn about Docker's disk file; verify the order, a failing command and the warning with a fake file
- [x] 4.8 Add `integrate` as in design D12, with `refresh` and the check for the merge; verify with a local bare repository as the remote: a squash merge, a merge commit, success without a merge, a failure, a lost connection, a failing refresh, a merge followed by an error, a push rejected once and then a retry, a kill after the merge, a dependent item, and five items with a limit of three
- [x] 4.9 Add `sync` for a moved base; verify a clean merge that breaks a test, a conflict, a base that moves after finalizing and between two attempts, a base that keeps moving, a commit added by hand, a kill during and after the merge, and that a large foreign change reaches no critic

## 5. Rounds

- [x] 5.1 Limit a round to one group and compare the plan's files with `HEAD`; verify three groups, no headings, a shared checklist, and a task that is deleted, reworded, moved or ticked outside the group
- [x] 5.2 Start every call fresh and add `leave_note` and the handover; verify the builder's arguments and prompt, the length limit, and that no critic prompt holds a note
- [x] 5.3 Apply the policy through a hook as well; verify the arguments with the fake agent, with a hook that crashes and one that hangs, with a project hook that answers `ask` one that answers `deny` and one that answers `defer`, with `grep`, `ToolSearch`, `git diff --output`, `rg --pre`, `find -delete`, a read outside the project, protected names in other spelling, and once by hand with real Claude calls: a conflicting allow rule, and a project hook that asks
- [x] 5.4 Order the checks, stop at the first failure and add the end-of-item mark; verify that no validator starts while tasks are open
- [x] 5.5 Read the markers for the loop and the person, and leave those tasks out of the builder's list; verify a group with only marked tasks, a tick by the builder, a marker in the middle of a sentence, and that OpenSpec still accepts the list
- [x] 5.6 Run loop tasks before the review and file person tasks, with `close` and `reject`; verify an unknown command name, a failing command, a rerun after a fix, a command that changes a tracked file, a later group that goes on, a rejection with its new entry, a close without an entry, and that plan text is never run

## 6. Review and approval

- [x] 6.1 Build the packet from plan documents and diff, and the coverage record; verify that a `.gitattributes` cannot hide a file, that the last line of a long design arrives, that the parts together contain every changed line of a 5,000-line change, and that a fault at line 2,900 reaches a critic
- [x] 6.2 Leave out protected and excluded files; verify that a secret in a protected file appears in no prompt, log or report
- [x] 6.3 Review only what is new after a fix, with findings by id, merged over parts; verify a finding resolved in one of two parts, a critic that keeps failing, a finding that is not mentioned, one withdrawn, a rebased branch, and a merged base that changes one file's diff
- [x] 6.4 Choose levels by rule and require providers; add `level` for the person; verify every boundary value, raising, the refused lowering by a critic, and an unavailable provider
- [x] 6.5 Add plan approval with `ask`, `critic` and `auto`, revise rounds and the hash; verify each mode, a rejection, a revision followed by a build, an item without a task list, a changed plan, and that the pass score is in no prompt
- [x] 6.6 Fix the config for the length of a run; verify an edit during a run

## 7. Reporting

- [x] 7.1 Record measurements and add `metrics`; verify unknown tokens, suspended time and disk space
- [x] 7.2 Write `status.json` and document its fields; verify with a reader that opens it continuously while the loop writes
- [x] 7.3 Write `dashboard.html` and remove the old dashboard guide; verify in a browser from disk: a running, a waiting and a stopped loop, and a title with markup
- [x] 7.4 Record decisions and add `why`; verify for all three approval modes

## 8. The skill and the proof

- [x] 8.1 Make `check` report every removed or missing config key with its replacement, refuse state from before this change, and refuse a git or Claude Code that is too old, warn when several items have no order, and check the `integrate` settings; add `--plan-approval` and `--max-open-items` to `init`; verify with a config and a state file of today
- [x] 8.2 Write at least three behaviour evals, one of which checks that the agent asks the person how plans are approved and how many items may be open; then update `SKILL.md` (user-invoked), `agents/openai.yaml`, references and the three `README.md` entries, and regenerate `site/`; verify with the evals against a baseline, `tools/lint_skills.py` and `tools/wiki.py --check`
- [x] 8.5 Add `detect` and `init --detected`, and have `SKILL.md` take an instruction or ask for confirmation; verify with an `openspec-roadmap` folder, several sources, no source, and an eval
- [ ] 8.3 Run the full test suite on Windows and in a Linux container
- [ ] 8.4 With the owner's agreement on cost, replay two finished changes from another repository, one of about 850 and one of about 2,400 added lines; verify by comparing tokens, time, rounds and findings with the original runs

## Workflow follow-up

- Replace the copy in `~/.claude/skills` after the owner agrees.
- Propose the second change: plug-in work sources and agents, configurable stages, parallel items.
