# Proposal

## Why

`headless-build-loop` lets code, not a model, decide when unattended work is done, but on a real repository it would approve code that no critic saw, grow one ever-longer session per item, and give up on the whole roadmap when a usage limit is hit. It also does not run on the owner's Windows machine: 15 of its 16 self-tests pass once PyYAML is supplied, and none of its npm-installed tools can be started. These faults have to go before the loop can take over from a weeks-long orchestrator session.

The skill lives only in `~/.claude/skills` today, so it has no history, no review and no install route.

## What Changes

- **Bring the loop into this repository** as the skill `headless-build-loop/`, with its program in `scripts/` as it is today. This needs the clarified wording of `AGENTS.md` rule 5, which comes first as a change of its own (design D1).
- **The skill is user-invoked only.** A run takes hours, spends quota and makes commits, so an agent may not start it because a request sounds similar.
- **BREAKING: every agent call starts a fresh session.** `builder.resume` is removed. A build round covers one task group and ends with a short handover for the next round.
- **BREAKING: critics review the whole git diff**, in parts when it is large. An item cannot finish while any critic has an unreviewed change. The truncated file excerpt is removed, and so is `on_error: ignore`, which let an item finish without its critic.
- **Review levels** (light, normal, heavy) picked by code from facts about the change. Heavy can require two providers. Only the person can lower a level.
- **Approval of plans** is set once per project: `ask` (default), `critic` with a pass score, or `auto`. Each decision is recorded with the rule that allowed it.
- **BREAKING: work happens in a git worktree per item**, on its own branch, with a commit per finished task group that stages only the item's own files. Projects without git are refused with a hint. `git.commit_per_item` is removed.
- **Usage limits, overload and lost connections wait** instead of counting as failed attempts. A stopped loop resumes at the step it was in, without repeating finished steps.
- **Checks run cheapest first and stop at the first failure**; expensive ones can be kept for the end of the item.
- **Agents cannot get around the checks** by deleting tasks, hiding files from the diff, or through allow rules in Claude's own settings.
- **At most 3 open items by default:** the loop starts nothing new while three of its branches wait to be merged.
- **Optional integration:** a project can list the commands that bring a finished item into the base. The loop holds no push, pull request or merge logic itself, checks the merge instead of the exit code, and repeats its checks when the base has moved. Without this setting an item ends as a local branch.
- **Finalizing can take several commands**, followed by checks, in one commit.
- **Tasks can be marked** for the loop (a command from the config) or for the person, so that they no longer block a builder.
- **A project hook that asks for a person is respected:** the call is refused and filed, never answered in the person's place.
- **The loop cleans up after itself:** temporary files after each step, the worktree when an item is done, and what the project's own cleanup commands remove, such as labelled containers.
- **Starting is one step:** `/headless-build-loop <what to build>`, or without an instruction the loop detects OpenSpec changes, a roadmap, Spec Kit features or a checklist and asks for confirmation.
- **Windows support:** `.cmd` tools start, paths survive, and a timeout ends the whole process tree.
- **Measurements** per step (tokens, time, suspended time, cost), a versioned `status.json`, and a local dashboard page, all written by the loop. The instructions that made an agent maintain the dashboard are removed.

**Out of scope, for a second change:** plug-in work sources (including `openspec-roadmap`) and agents, configurable stages, parallel items, publishing the dashboard. Built-in support for a code host is not planned: `integrate` runs the project's own commands.

## Capabilities

### New Capabilities

- `build-loop-execution`: how an item moves through rounds: sessions, handovers, checks, waiting, stopping, resuming and running processes.
- `build-loop-review`: how plans are approved and code is reviewed: coverage, levels, providers and verdicts.
- `build-loop-workspace`: where the work happens and what is committed.
- `build-loop-reporting`: measurements, `status.json`, the dashboard page and the decision trail.

### Modified Capabilities

None.

## Impact

- New: `headless-build-loop/` (`SKILL.md`, scripts, references, templates, tests, evals), entries in `README.md`, regenerated `site/`.
- Config: existing `autoloop.yaml` files need edits; `autoloop check` names each removed key and its replacement.
- Dependencies: Python 3.10+, git 2.41+ (`--attr-source`), `uv`, and PyYAML, pinned inside the script.
- Data: diffs and plan documents go to every provider the project lists as a critic.
- The copy in `~/.claude/skills` is replaced only after the owner agrees.
