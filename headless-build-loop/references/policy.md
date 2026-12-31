# Permission policy

Every tool call of a builder passes the loop's hook first, which answers from `permissions` in `autoloop.yaml` as it was
when the run started. That includes calls which the person's or project's own Claude settings allow. No person is asked during a run.

## Decision order

| Tool | Rule |
|---|---|
| `Write`, `Edit`, `MultiEdit`, `NotebookEdit` | refused outside the project, under `deny_paths` or `protected_paths`, and for plan documents; allowed under `write_paths`; otherwise refused |
| `Read`, `Glob`, `Grep`, `LS` | refused outside the project or under `deny_paths`; otherwise allowed |
| `Bash` | `commands.deny` refuses. A command that is listed literally in `commands.allow` runs, whatever it holds; validators are listed this way by the loop. `ls`, `cat`, `head`, `tail`, `grep`, `rg`, `find`, `wc` and `git status`, `diff`, `log`, `show` run when they only read inside the project. Pipes, redirects, `&&`, `;` and `$(` are refused. Then the patterns of `commands.allow` count. |
| `WebFetch`, `WebSearch` | only with `web: true` |
| tools in `allow_tools` | allowed |
| anything else | refused, with one inbox entry, so that the person can widen the policy for the next run |

The loop can only refuse more than the project does. When a hook of the project answers `deny`, the call does not run.
When it answers `ask`, the call does not run either, because there is nobody to ask: the inbox gets one entry and the
round goes on. When the loop's hook itself crashes or hangs, the call is refused; Claude Code before 2.1.295 would let
it through, so `check` refuses those versions.

## What is written where

- Build and fix rounds may write `write_paths`, the decisions file and the item's task list. Prepare and revise rounds
  may write only the plan.
- `generated_paths` are files that tools write and that belong in the commit, such as a lock file. The builder's edit
  tools may not touch them.
- After a round the loop looks at every changed file. Tracked files outside these paths are put back. New files outside
  them are moved to `.autoloop/items/<item>/strays/` before the final checks and reported once. A changed file under
  `deny_paths` stops the item.

## Patterns

- Paths are relative to the project. `*` also crosses `/`; `**/x` also matches `x` at the top; `dir/**` also matches
  `dir`. Links are resolved first. On Windows and macOS upper and lower case are the same.
- Commands are compared as a whole. `npm test*` allows `npm test -- --ci`, but not `npm test; rm -rf ~`.

## Limits

- A command that is allowed runs with the person's rights, and so do the scripts and tests it starts. Keep secrets out
  of the project, and run plans from strangers in a container or virtual machine.
- `deny_paths` keeps files from the builder's tools, from prompts and from reviews, not from a program that a validator starts.

A command or test can change a file without the write tools. Before each commit the loop therefore compares the files
themselves: a changed file under `deny_paths` stops the item, one under `protected_paths` is put back and fails the round,
and a new one there is not committed.
Only the final commands of the loop itself may write `protected_paths`.
