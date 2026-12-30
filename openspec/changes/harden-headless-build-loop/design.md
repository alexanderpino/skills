# Design

## Context

Today's code is `~/.claude/skills/headless-build-loop` (about 1,700 lines: `autoloop.py`, `loopcore.py`, `plans.py`, `gate_mcp.py`). Line numbers below refer to that copy, which task 1.1 imports unchanged. See `proposal.md` for the motivation.

Checked on 30 December 2026 on Windows 11 with Python 3.14, Claude Code 2.1.358 and agy 1.6.6:

| Fact | Evidence |
|---|---|
| Critics get at most the first 6,000 characters of each changed file and 60,000 in all, as file text and not as a diff | `loopcore.py`, `changed_files_excerpt`. A recent 107-file change in another repository was a 462,170-character diff |
| That excerpt ignores `deny_paths` | same function |
| One session per item is the default | `loopcore.py` `DEFAULTS`, `run_builder` passes `--resume` |
| Any two builder errors in a row fail the item, and the run goes on with the next | `autoloop.py`, `run_item` and `cmd_run` |
| Every validator runs even when tasks are open | `run_validators` |
| `git add -A` on commit | `git_commit` |
| Backslashes are lost: `C:\Tools\py.exe` becomes `C:Toolspy.exe` | `shlex.split` in `as_argv`; explains the one failing self-test |
| `gemini` and `openspec` are `.CMD` files, and starting them by bare name raises `FileNotFoundError` | tried with `subprocess.run` |
| A 2-second timeout returned after 12.4 seconds, because a grandchild held the output pipe | tried with `subprocess.run(timeout=2)` |
| `*.py -diff` in a `.gitattributes` that the builder may write turns the diff of `a.py` into "Binary files differ"; `git --attr-source=<empty tree>` shows the lines again | tried |
| After a squash merge the branch is no ancestor of the base, but `git merge-tree --write-tree <base> <branch>` gives the base's own tree, until the base changes the same lines again | tried |
| Allow rules from settings files approve a call before the permission-prompt tool is asked; hooks come before both | Agent SDK docs, permission evaluation order |
| Claude reports limits as a `rate_limit_event` with `status: "rejected"` and an optional `resetsAt`; error categories include `rate_limit`, `overloaded`, `server_error`, `authentication_failed`, `billing_error`, `model_not_found` | Claude Code docs: headless mode, Agent SDK reference |

## Goals / Non-Goals

**Goals**
- Guarantees rest on facts the loop can check (commits, exit codes, delivered parts), never on what a model says it did.
- Every fault in the table gets a test that fails on the imported code.

**Non-Goals**
- A sandbox. The permission gate limits what an agent asks for; builders still run as the person.
- A general workflow engine. Stages stay fixed until the second change.

## Decisions

### D1. The program stays inside the skill

`headless-build-loop/scripts/` keeps `autoloop.py` as the only entry point, with the modules beside it, each under 1,000 lines. `autoloop.py` pins PyYAML in an inline script header and is run with `uv run --script`; without `uv`, `SKILL.md` gives the virtual environment instead.

Rule 5 of `AGENTS.md` says "one self-contained file" and "no module tree". The owner has said that the rule is not meant for a tool that a skill runs, but for code that a project builds on. The wording and the linter's `--help` check (entry points only) are corrected in a separate change that this one depends on.

The skill is user-invoked: `disable-model-invocation: true`, `agents/openai.yaml` with `allow_implicit_invocation: false`, and a description that says so (rule 2). Schedulers call `autoloop.py` directly. The cost: an agent asked in plain words to "work through the plan" will not find the loop by itself.

*Rejected:* an installable tool in `apps/` with a thin skill: a second place to version and install, for a rule that was not meant this way.

### D2. Steps, and one place that saves them

A pure function takes the saved state and returns the next step, so tests cover every order without running agents.

| Step | Next when it succeeds | Otherwise |
|---|---|---|
| `workspace` (worktree, setup) | `prepare` if the task list is missing, else `approve_plan` | park: needs the person |
| `prepare` (writes only the plan's missing files; commit) | `approve_plan` | again, at most twice, then park |
| `approve_plan` | `build` of the first open group, or `final_checks` when every task is already ticked | `critic`: `revise`, until `approval.max_rounds`, then park. `ask`: park until approved; a rejection with a reason starts `revise` |
| `revise` (writes only the plan's files; commit) | `approve_plan` | park |
| `build` → `check` → `commit`, per group | next group, or `final_checks` | `build` again with feedback, until `rounds.max` or a stall, then park |
| `final_checks` | `review` | `fix`, or park when the limit for fix rounds is reached |
| `review` | `finalize` | `fix`, or park when the limit for fix rounds is reached |
| `fix` → `check` → `commit` | `final_checks`; without changes there is no commit | as `build`, with the limit for fix rounds |
| `finalize` (framework command; commit) | done | park |

`rounds.max_fix` (default 3) counts every `fix` of the item, whether checks or critics asked for it, so the way back to `final_checks` is limited too. Stall detection covers these rounds as well.

Any step can also end in `waiting` (D9), which returns to the same step. A parked item keeps its step; `approve`, `reject`, `answer` or `run --retry` lets it go on.

`state.json` stores `in_flight` (step id, attempt, start) before a step, adds the process group and its start time right after the process has started, and stores the result after the step. A process is only ended when its start time matches. On restart the loop first ends a surviving process group of that step, then:
- Every step that commits (`prepare`, `revise`, `commit`, `finalize`): first look in `base..HEAD` for its trailer `Autoloop-Step: <item id>/<step id>`. When it is there, the step had finished and only its result was not saved.
- `finalize` without that trailer: everything was committed before it, so the loop restores `finalize_paths` in its own worktree to `HEAD`, removes untracked files below them, and runs the command again.
- All other steps, and the agent part of `prepare` and `revise`: run again; the attempt is not counted. A review keeps the parts already answered.

The item id is a random id that an item gets at its first start. It is kept in `state.json` across restarts; only `--fresh` makes a new one. `--fresh` never deletes a branch: when `autoloop/<item>` exists, the new one is `autoloop/<item>-2`, and so on.

Review comes before `finalize`, because a fix may need the plan that archiving moves. The finalize commit is exempt from review only if it touches nothing outside `finalize_paths`; otherwise it is undone in the worktree and the item is parked.

**Retry after a corrected plan.** The loop stores the hash of the checkout's committed plan each time it takes that plan over. `run --retry` imports it again only when the checkout has changed since: as a commit on the item's branch, with ticks kept for tasks whose text is unchanged, after which the item goes to `approve_plan`. When the plan was also revised on the item's branch, the item stays parked and the message names both versions. `--retry` resets the counters for rounds and fixes.

**End of a run.** The loop waits while any item has a known time to go on. When every open item needs the person, or depends on one that does, it writes the report and exits with code 3. Approvals and answers are files in the inbox, which a running loop never overwrites. It reads them between steps and, while it waits, at every heartbeat, so an approval for one item is not held up by another item's usage limit.

**Open items.** An item counts as open from its first commit on a branch of the loop until that branch is merged, whether it is being built, parked or done. With `limits.max_open_items` (default 3) open, the loop starts no new item and goes on with the open ones. When none of them can go on, the run ends as above, and the message names the branches to merge and the questions to answer. `init` takes `--max-open-items`, and `SKILL.md` has the agent ask for it together with the way plans are approved.

`run.lock` holds the process id and its start time; a lock whose process is gone is taken over.

### D3. Task groups

Groups are the `##` headings in the item's task list that contain checkboxes; without headings the list is one group. For a checklist item, only its own section counts.

After each `build` and `fix`, before anything else, the plan's files must equal the version in `HEAD` once checkboxes are normalised, and only boxes of the current group may have changed from open to ticked. Deleting, rewording or moving a task therefore fails the round.

`rounds.max` becomes a limit per group. Critics run when all groups are finished: reviewing after each group would find faults sooner, but costs a review per group and judges half-finished work. *Risk accepted:* a wrong turn in group 1 is found late; plan approval is there to catch it.

### D4. Handover through the gate, not through a file

The gate's MCP server gets a tool `leave_note(text)`. The builder has no write access to `.autoloop/`, and a tool can refuse 4,001 characters at once. The loop writes the rest of the handover from its own state. Documents are given as paths; only the item's brief, open tasks, findings and handover are in the prompt.

`builder.autocompact` (default 120000, passed as `--autocompact`; Claude Code's minimum is 100000) is a ceiling for a round that grows anyway. `model` and the new `effort` are set per role. `gate_mcp.py` gets a `--state-dir`, so that inbox and journal stay in the person's checkout while the builder works in a worktree.

**The gate sees every call.** Claude Code applies allow rules from settings files before it asks the permission-prompt tool, so an existing `Bash(git push *)` rule would bypass the policy. The loop therefore also passes a `PreToolUse` hook through `--settings`, which applies the same policy to every call, and starts Claude with `--permission-mode manual`. By default a hook that crashes or times out lets the call through, and settings can switch hooks off. The hook entry therefore has `"onFailure": "block"`, and the passed settings have `"disableAllHooks": false`. `check` refuses a Claude Code older than 2.1.295, which lacks `onFailure`.

The hook always gives a decision, so that no allow rule of the person comes into play:
1. What the policy denies is refused.
2. The read-only commands `ls`, `cat`, `head`, `tail`, `grep`, `rg`, `find`, `wc`, `git status`, `git diff`, `git log` and `git show` are split into words by the hook. They are refused when they hold a pipe, redirect or other shell operator, an unquoted `~`, `$`, `*`, `?` or `[`, a path that resolves outside the worktree or matches `deny_paths`, an option before the git subcommand (`-c`, `-C`, `--git-dir`), or an option that writes or starts a program: `--output`, `--ext-diff` and `--textconv` for git, `--pre` for `rg`, and `-exec`, `-execdir`, `-ok`, `-okdir`, `-delete`, `-fprint*` and `-fls` for `find`. Otherwise they are allowed. These refusals also apply when `commands.allow` matches.
3. `ToolSearch`, `TodoWrite`, and `Read`, `Glob` and `Grep` on allowed paths are allowed.
4. What else the policy allows is allowed. The rest is refused, with one inbox entry per kind. `Agent` and `PowerShell` stay refused unless the project allows them, because the policy reads neither a subagent's work nor PowerShell syntax.

Paths and patterns are compared without regard to case on Windows and macOS; today `Config/.ENV` slips past `**/.env`.

*Limit:* a recursive search can show lines of a protected file that is tracked by git. Untracked secrets are not in the worktree at all.

*Rejected:* leaving out settings with `--setting-sources`: it could also drop the project's own instructions and guards.

### D5. The review packet

The base is the commit at which the item's branch started. The packet comes from `git --attr-source=<empty tree> diff --no-ext-diff --no-textconv -M <from> <to>`, so attributes in the repository cannot hide a file. A file is binary when its content holds a NUL byte. The packet is split at file borders, then at hunks, then at lines with the hunk header repeated. `review.part_chars` (default 60,000) limits one part. Every call holds the item's brief, the list of all changed files with line counts, "part k of n", and its part. The plan documents go through the same parts and the same record, both when a plan is approved and when code is reviewed; paths alone would not show what a critic read.

Coverage is a record per critic: commit range, part number, hash of the part, answer valid or not. An item is reviewed when for each critic the valid parts cover base to head. The loop therefore proves that a part was **delivered and answered**; whether the critic thought about it cannot be proven.

After a fix the range is `<last reviewed commit>..<head>`, plus the open findings with ids. The answer must give each id `open`, `resolved` or `withdrawn`; a missing id stays open. When a review has several parts, a finding is closed if at least one part closes it and no part calls it open; parts that do not mention it change nothing. When the base moves (the branch was rebased or a dependency merged into it), all coverage is void.

Faults that span parts: critics run with the worktree as working directory and may read other files. That is help, not a guarantee.

*Rejected:* giving the critic a path to the whole diff. Cheaper, but nobody can tell what it read.

### D6. Levels and approval

```yaml
approval:
  plan: ask                # ask | critic | auto
  pass_score: 9            # only for critic
  max_rounds: 3
review:
  part_chars: 60000
  exclude: ["**/*.lock"]   # listed as not reviewed, never silently
  levels:
    light:  { critics: 1 }
    normal: { critics: 1 }
    heavy:  { critics: 2, distinct_providers: true }
  rules:                   # highest match wins; no match = normal
    - { level: light, max_lines: 50, max_files: 3 }
    - { level: heavy, paths: ["src/net/**"] }
    - { level: heavy, min_lines: 2000 }
critics:                   # in order of preference
  - { name: opus, provider: anthropic, command: [...] }
  - { name: neon, provider: google, command: [...], prompt: file,
      wait_patterns: ["subscriber fell behind"] }
```

For a plan there is no diff yet. Its level comes from paths named in the plan documents and a `Review-Level:` line in them, which can only raise it. A critic can raise it with `"raise_to"` in its answer; a lower value is recorded and ignored. The person sets a level with `autoloop.py level <item> <level> "<reason>"`.

In `critic` mode a plan that does not pass gets a `revise` round: a builder that may write only the item's plan documents. The approval stores a hash of those documents as committed in the worktree, with the checkboxes normalised.

The pass score is not in any prompt. Critics can still read files on this machine, including `autoloop.yaml` and protected paths, unless their own tool denies it. The templates for Claude and agy set those denials; the limit is documented for others.

`ask` puts a request in the inbox; `autoloop.py approve <item>` or `autoloop.py reject <item> "<why>"` answers it. `init` stays non-interactive and takes `--plan-approval`; `SKILL.md` tells the agent to ask the person first and to explain `critic` and `auto`.

The run holds a copy of the config from its start in `.autoloop/`, and records its hash.

### D7. Worktrees

`workspace.root` defaults to `../.autoloop-worktrees/<repository>/`; branches are `autoloop/<item>`; `workspace.setup` lists commands for a new worktree (submodules, package install). State stays in `.autoloop/` of the person's checkout, so removing a worktree loses no history.

The plan's existing files must be committed, and present in the commit the worktree starts from; this matters for an item that starts from a dependency's branch. Files that `prepare` still has to write are exempt. The base is `workspace.base` (default: the branch checked out when the run starts), or the branch that contains all other unmerged dependencies.

A branch counts as merged when it is an ancestor of the base, or when `git merge-tree --write-tree` gives the base's own tree, which covers squash merges. When the base has since changed the same lines this cannot be seen, so `autoloop.py integrated <item>` lets the person say it. A deleted branch that is not known as merged makes its dependants wait with that message.

**Changed files** come from `git status --porcelain=v1 -z --untracked-files=all`, at two moments:
- After the agent, before any validator. The hook has seen every file that the agent wrote; one that git ignores fails the round and is named, because it would be neither committed nor reviewed, and would be lost with the worktree.
- After the validators, because they write files too.

The rule is the same both times. A path in `deny_paths` parks the item at once. Files in `write_paths`, `generated_paths` (such as lockfiles), the task list and the decisions file are committed and reviewed. A **tracked** file changed outside these lists fails the round; the loop then restores it to `HEAD` in its own worktree, because the builder may not. The template lists the common lockfiles as generated. An **untracked** file outside them is a stray: it is never committed, it is named in the feedback and once in the report, and it does not fail the round, because the builder is told to run the validators and those leave files it may not delete.

Untracked files that `workspace.setup` left are recorded after setup, stay in place and are never committed. Before `final_checks` the loop moves all other strays to `.autoloop/items/<item>/strays/`. The final checks therefore prove that the committed files are enough, and a source file in the wrong place shows up as a failure there.

Staging is `git add --` with the names. `finalize` has its own list, `frameworks.<name>.finalize_paths`.

*Rejected:* a shadow repository for projects without git: a second mechanism for a rare case.

### D8. Running processes

One function starts every process:
- The program is looked up on `PATH`, on Windows without the current folder: an agent could plant an `openspec.cmd` in the project. A `.cmd` or `.bat` file is started through `cmd.exe /d /s /c`, and the loop refuses arguments that hold `& | < > ^ % ! "` or a line break for those, because `cmd.exe` interprets them again. Every argument is quoted, so parentheses are safe. Prompts therefore never travel as arguments, and the builder's rules go in with `--append-system-prompt-file`: `prompt: stdin` (default) or `prompt: file`, with `{prompt_file}` in the command.
- Commands in the config are a list, or a string that is split by the platform's own rules. `validators[].run` stays a shell line, because the person wrote it, and gets no `{name}` or `{id}`. Framework commands do get them, and run without a shell. Item names must match `[A-Za-z0-9][A-Za-z0-9._-]*` and not contain `..`, because they also become branch and folder names.
- A stop signal (Ctrl+C, `SIGTERM`, Ctrl+Break) ends the running steps and then the loop, with exit code 130.
- Output goes to files, not pipes, so a helper that outlives its parent cannot hold the step open.
- Windows: a job object per step, the process created suspended, assigned, then resumed. The job ends its processes if the loop dies; on a normal end that flag is cleared first, so shared helpers such as `mspdbsrv` survive. macOS and Linux: a new session per step, and a signal to its process group.
- Limit: on macOS and Linux a process that starts its own session escapes the group. This is documented.
- After the loop itself was killed, macOS and Linux have no job object; the restart ends the group stored in `in_flight`.

A heartbeat wakes every 5 seconds. A gap of more than 60 seconds between two beats is counted as sleep and added to the step's limit. This avoids clocks that differ per system in whether they count sleep.

### D9. Failures

| Class | Claude | Other tools | Effect |
|---|---|---|---|
| wait | `rate_limit`, `overloaded`, `server_error`, `rate_limit_event` rejected, `api_retry` with `error_status: null` (no connection) | `wait_patterns` per critic | the provider waits |
| person | `authentication_failed`, `billing_error`, `model_not_found`, `credits_required` | `person_patterns` | stop the run |
| work | everything else, including `error_max_turns` | everything else | counts as a round |

Only the way a call **ended** counts, and only when it failed: a dropped connection that Claude itself recovered from is not a reason to repeat a round, and `wait_patterns` are matched against the error output of a failed call, never against an answer.

Builder, advisors and critics each have a `provider`. Waiting belongs to the limit's scope: the provider, or the provider and model when the limit names a model. Every step in that scope waits, and other steps go on. A reset time is a clock time and has no maximum, so a weekly limit simply means a long wait. Without a reset time, or with one that has passed, the pauses are 1, 2, 4 … 30 minutes; after `limits.max_wait_hours` of working time (default 12) all items waiting on that scope are parked together. A pause is never shorter than a minute.

A critic's unknown failure counts towards `review.max_errors` (default 2 per part), after which the item is parked; it never counts as a pass.

One step runs at a time, over all items. An item that waits or is parked gives way to the next one that can go on.

### D10. Reporting

`metrics.jsonl` gets a line per step. `status.json` is written to a temporary file and moved into place, on each state change and by the heartbeat once a minute; on Windows the move is retried when a reader holds the file. `dashboard.html` is a fixed template with the status embedded as JSON (with `<` escaped) and drawn with `textContent`; it reloads itself every 30 seconds. `references/dashboard.md` and its polling script are removed. Publishing elsewhere can read `status.json`, whose fields are documented with `schema: 1`.

### D11. Cleaning up

The loop removes what it can prove is its own, and leaves the rest alone. Agents are not asked to remember it.

| What | When |
|---|---|
| Temporary files: each step gets its own folder through `TEMP`, `TMP` and `TMPDIR`, with a short path (`limits.temp_root`, default a folder in the system's temporary folder), because socket paths may hold only about 100 characters | after the step, also after a failure; leftovers of a crash at the next start |
| Worktree with its build output | when the item is done, and when it is parked without uncommitted changes. The branch keeps every commit, and `workspace` rebuilds the worktree when the item goes on. `workspace.remove: merged` waits until the branch is merged, `never` keeps it |
| Strays, logs and prompts | after `limits.keep_logs_days` (default 30) since the item last did something, whatever its state. The journal is cut by the same age; decisions, open inbox items and measurements stay |
| Worktrees kept by `never`, by `merged` or by an older `--fresh` | `autoloop.py clean`, which lists them with their size and removes those without uncommitted changes |
| Anything else, such as containers, volumes and package caches | `cleanup.after_item` and `cleanup.after_run`: commands that the project configures |

**Removing a worktree.** Git refuses without `--force` when there are untracked files or submodules, which is normal after setup and tests. The loop therefore checks by itself: no tracked file is changed, inside submodules either; strays have been moved to the item's logs; the only untracked files left are those recorded after setup. Only then does it use `--force`. Links and junctions are removed as links, never followed. The removal is first noted in `state.json`, so one that was interrupted or met a file in use is tried again before the next step and at the next start.

**Order.** `cleanup.after_item` runs in the worktree, before it is removed, for done and for parked items: `docker compose down` needs its file, and a container can hold the folder open. `cleanup.after_run` runs in the checkout.

**Containers** cannot be recognised in general, so the loop sets `AUTOLOOP_PROJECT` and `AUTOLOOP_ITEM` for every command. A project that labels its containers and images with them can remove exactly those, also the ones a crash left behind. The template shows, commented out, `docker image prune -a --filter label=…`; without `-a` tagged images would stay. The build cache has no label filter, so the template's `docker builder prune --filter until=168h` carries the note that it also affects other projects. The loop itself has no command that removes unused images or volumes.

A failing cleanup is reported and never fails an item.

**Disk space.** Before each step the loop looks at the drives of the worktrees, the state folder and the temporary folder. Below `limits.min_free_gb` (default 10) it first tries pending removals, and then stops the run.

**Shrinking Docker's disk file on Windows** is left to the person. Removing images frees space inside that file, but the file itself stays large until it is compacted, which needs Docker stopped and administrator rights. When `limits.docker_disk_warn_gb` is set, the status names the file and its size.

Each step's measurement holds the free disk space before and after, so `metrics` shows which item or check uses the most. This is approximate, because other programs write too.

*Rejected:* instructions to agents only. They stay as one line in the builder's rules ("commands may write temporary files to `$TMPDIR`; do not write there with the Write tool"), but nothing depends on them.

## Risks / Trade-offs

- [The change is big] → Each task group leaves the tool working and can be merged by itself; groups 1 to 3 are already useful without the rest.
- [Fresh sessions read some files again] → Accepted: re-reading a long session on every request cost more in the measured sessions. The replay in task 8.4 checks it.
- [Large diffs cost more to review] → That is the price of coverage; `exclude` and levels limit it, and `metrics` shows it.
- [Suspended start through a job object needs `ctypes`] → Task 2.3 tries it first. If it fails, the fallback is `taskkill /T /F`, which misses orphans, and the spec scenario decides whether that is enough.
- [A provider changes its error format] → Unknown failures count as work, so the loop stops instead of waiting for ever.
- [Diffs contain secrets that are not in `deny_paths`] → Documented; only listed providers receive anything.

## Migration Plan

1. Import the present files unchanged in one commit, so that later diffs show what changed.
2. Existing configs: `autoloop check` reports `builder.resume`, `git.commit_per_item`, `critics[].on_error` and a missing `provider`, each with its replacement. State from before this change is refused with the advice to use `--fresh`.
3. The copy in `~/.claude/skills` stays until the owner agrees to replace it. Going back means keeping that copy.
