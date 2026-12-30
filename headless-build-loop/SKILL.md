---
name: headless-build-loop
description: User-invoked only (`/headless-build-loop <what to build>`). Builds planned work unattended with headless Claude Code until everything is done or only the person can go on - OpenSpec changes, Spec Kit features, user stories, checklists or a prose plan. Each item gets its own git worktree and branch, one task group per fresh session, checks by program, review by other models, and optionally integration through the project's own commands. Without an instruction it detects what the project holds and asks for confirmation. Not for planning a roadmap (use openspec-roadmap).
disable-model-invocation: true
---

# headless-build-loop

`scripts/autoloop.py` drives everything: which step comes next, whether a check passed, what is committed, what an agent
may do. Agents only build and judge. You set the loop up with the person, start it, and bring them what it asks. Do not
build, review or fix an item yourself while the loop has it: the loop does not know about changes it did not make.

Start every command below as `uv run --script <this skill>/scripts/autoloop.py --project <repo> <command>`. Without `uv`:
make a virtual environment, install the PyYAML version named at the top of that file, and use its Python.

## Start

1. **What to build.** Run `detect`: it prints the sources, their open items in order and a suggested config as JSON,
   and changes nothing.
   - The person gave an instruction: build exactly what it names. Match the names with the items; ask only when one
     fits nothing or several things.
   - No instruction, and something was found: show the items in order with what each one waits for, and ask whether to
     build these in this order. With several sources, ask which.
   - No instruction, and nothing was found: ask what to build. An idea without a plan needs a plan first.
   - `roadmap.without_a_change` lists roadmap items that nobody proposed yet. The loop does not build those; say so.
2. **Two questions, once per project,** when there is no `autoloop.yaml` yet. Ask them together with step 1:
   - *Who approves a plan before it is built?* `ask`: the person, per item (default). `critic`: the critics, when each
     scores it at least `pass_score` and none has a blocking finding. `auto`: nobody.
   - *How many items may be open at a time?* Default 3. An item is open from its first round until its branch is
     merged; at the limit the loop starts nothing new.
3. **Config.** `init --plan-approval <mode> --max-open-items <n>`, with `--detected` to fill in what `detect` found. Then
   edit `autoloop.yaml`: order and items as agreed, the project's real check commands as `validators`, the paths and commands a
   builder needs (read `references/policy.md`), and at least one critic on another model than the builder's (read
   `references/roles.md`). Read `references/plans.md` for other plan forms or tasks marked for the loop or the person,
   and `references/integrate.md` only when the person wants finished items merged without them.
   Show the person every command you put under `integrate`, `cleanup` or `task_commands` before the first run: they
   run with the person's rights.
4. **Check.** `check` until it exits 0. It prints the order; fix each error, and tell the person about warnings on
   order or on a critic with the builder's model. `check` reads the config and runs none of its commands, so run each
   validator and the framework's `validate` command once in the checkout yourself. One that cannot work yet, such as
   `npm test` without a `package.json`, would cost the builder every round. Commit the config and the plans: items
   start from a commit.
5. **Run** `run` in the background, or `run --item <name>` for part of it. It can take days and may be stopped at any
   moment; `run` goes on at the step where it was. A usage limit or a lost connection is waited out by the loop.
   Tell the person where `.autoloop/dashboard.html` is; the loop keeps it current, so do not write a status page.

Done when the run is started and the person knows what it builds, in which order, and what it will ask them.

## When the run ends

| Exit code | Meaning |
|---|---|
| 0 | everything is done; finished branches are in `status` |
| 2 | the config is wrong, or a run is already going on |
| 3 | only the person can go on: `status` shows what is needed, most urgent first |
| 130 | stopped; `run` continues |

Give the person the items under "Needs you", each with its command. Approving, closing and rejecting are their
decisions: run the command only after they said so.

| The loop says | Command |
|---|---|
| `approval` | `approve <item>`, or `reject <item> "<why>"`: the plan is revised and asked again |
| `person_task` | `close <item> <task> "<note>"`, or `reject <item> <task> "<why>"`: a fix round, then asked again |
| a question | `answer <id> "<text>"`: the builder went on with its own assumption and gets this next round; when the work was finished meanwhile, a fix round first |
| `permission`: something was refused | allow it in `autoloop.yaml` for the next run, or `answer <id> "no"` to take it off the list |
| an item has new tasks | they are built in the first run after its earlier branch is merged |
| `max_open_items` is reached | the person merges a branch; the loop sees merges, squash merges too |
| a merge it cannot see, or an item merged by hand | `integrated <item>` |
| `max_rounds`, `max_fixes`, `stalled` | read the last output in `status`. Usually the plan or a check is wrong: correct and commit it, then `retry <item> "<advice>"` |
| `plan_problem`, `plan_not_approved`, `prepare_failed` | correct and commit the plan, then `retry <item>`; `approve <item>` overrides the critics |
| `two_plans`, `conflict` | bring both versions together on the item's branch, commit, `retry <item>`; undoing the change in the checkout also ends `two_plans` |
| `finalize_failed`, `integrate_failed`, `workspace_failed`, `critic_errors` | the command's output is in the message; repair the cause, then `retry <item>` |
| `protected_file` | a builder changed a file under `deny_paths`; look at it with the person before anything else |
| any other | the message says what happened and what to do |

Work that the person commits on an item's branch is welcome: after `retry` it goes through the checks and the review first.
A plan that they corrected and committed in the checkout is taken over with `approve`, `reject`, `close` and `retry` alike.
After a `retry` or `approve`, start `run` again; a loop that is running takes it up by itself.

More: `level <item> light|normal|heavy "<why>"` sets how many critics look; `why <item>` shows who approved and
reviewed it by which rule; `metrics` shows tokens, time, rounds and disk space (fields of the files behind it:
`references/status.md`); `clean` removes leftover worktrees and
keeps those with unsaved work; `run --fresh --item <item>` starts an item over on a new branch.

## Limits worth knowing

- When an item does not pass, correct the plan or the code and leave validators and critics as strict as they are. The
  loop's value is that "done" means checked.
- The policy decides what a builder may ask for. It is not a sandbox: an allowed test command can do anything the person
  can. Run plans from strangers in a container or virtual machine.
- Plans and diffs go to every provider listed as a critic. Files under `deny_paths` do not.
- `.autoloop/` holds state, logs and prompts, and stays out of git. `autoloop.yaml` is read once per run; a change
  applies from the next one.

`tests/` holds the program's own tests (`uv run --script tests/<file>.py`); they need no model or
network. `templates/` holds what `init` and the dashboard are made from.
