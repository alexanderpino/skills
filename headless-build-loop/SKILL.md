---
name: headless-build-loop
description: Run a roadmap of work unattended to completion with headless Claude Code - any plan form (OpenSpec changes, Spec Kit features, user stories, checklists, freeform plans), with advisors, mechanical validators and other-model critics per round, a declarative YAML permission gate, a non-blocking question inbox and a live run dashboard. Use when the user wants agents to keep going without asking, to finish OpenSpec/Spec Kit changes or stories autonomously, to run "the loop" over a plan, or to follow such a run on a dashboard.
---

# headless-build-loop

A Python harness drives `claude -p` per round. The loop, not the model, decides when work is
done; that is why it keeps going instead of asking.

```
for each work item, in roadmap order (dependencies first):
  prepare  (only if the item has no task list yet: builder writes tasks.md, nothing else)
  repeat:
    advisors    advice, never decisions          (plan | stuck | every_round)
    builder     headless claude -p, gated        (writes code, ticks tasks)
    validators  mechanical hard gate             (tasks-complete, framework validate, yours)
    critics     other model, sealed review       (only when every validator passes)
  until validators pass and no critic has a blocking finding
  finalize      e.g. `openspec archive`, optional git commit
```

Why it does not stop to ask: `AskUserQuestion` is disabled; questions go to the
`ask_person` MCP tool, which files them in `.autoloop/inbox/` and tells the builder to continue
with its default; permissions go to `--permission-prompt-tool`, answered from YAML, never by a
person. Read `references/roles.md` before tuning advisors, validators or critics.

## Steps

1. **Set up.** In the project root run `uv run --script <skill>/scripts/autoloop.py init`; every
   `autoloop.py` command below starts the same way. It writes
   `autoloop.yaml` and adds `.autoloop/` to `.gitignore`. Requires `uv`, which
   fetches the pinned PyYAML, and a signed-in `claude` (`claude auth status`).
2. **Describe the work** in `plans:`. Pick the source type per plan form; see
   `references/plans.md` for what each parser reads and how it decides "complete".
   Put cross-plan order and dependencies in `roadmap:`.
3. **Fill the gate.** `permissions.write_paths` and `commands.allow` decide everything the
   builder may do. Plan documents are read-only to it, except ticking boxes in the task list.
   See `references/policy.md`.
4. **Configure the three roles.** At least one validator (required). Critics on a different
   model than the builder; `check` warns when they match. Advisors are optional.
5. **Check:** `autoloop.py check` - shows errors, warnings and the ordered roadmap. Fix every
   error. Treat a same-model warning as a design flaw, not noise.
6. **Dry run:** `autoloop.py run --dry-run` - order, dependencies, which items need a prepare round.
7. **Run:** `autoloop.py run` (optionally `--item <ref>`, `--max-rounds N`). It is resumable:
   rerun continues where it stopped; `--retry` retries failed items, `--fresh` forgets state.
   **Dashboard**, when the person wants to follow the run (who is doing what, what is done, what comes): read
   `references/dashboard.md` and keep that page current for as long as the run lasts.
8. **Afterwards:** read `.autoloop/REPORT.md`, then `autoloop.py inbox`. Answer with
   `autoloop.py answer Q-0003 "..."`; answers reach the builder in that item's next round and
   override its default. Read `DECISIONS.md` for every assumption the builder made.

## Item outcomes

| Status | Meaning | What to do |
|---|---|---|
| done | validators pass, no blocking critic finding, finalize succeeded | nothing |
| skipped_complete | all tasks were already ticked at discovery | nothing (set `skip_complete: false` to re-verify) |
| stalled | same unresolved findings `stall_after` rounds in a row, after a stuck-advisor round | read the round's `feedback.md`; change the plan or the config, `run --retry` |
| max_rounds | still failing after `rounds.max` | same |
| blocked | a dependency did not finish | fix the dependency |
| builder_error / prepare_failed / finalize_failed | process failure | read `.autoloop/items/<item>/` logs |

## Rules

- Never weaken a validator to make an item pass; a failing gate means the work is not done.
- Never let a critic run on the builder's model; correlated errors pass silently.
- A critic that does not return its JSON verdict blocks completion (`on_error: block` default). Fix
  the command instead of setting `on_error: ignore`.
- Do not hand the builder secrets: tokens stay in environment variables, never in `autoloop.yaml`.
- Rounds are bounded per item; keep `rounds.max` modest on subscription plans.

## Files

- `scripts/autoloop.py` - CLI and orchestration
- `scripts/plans.py` - plan adapters and roadmap ordering
- `scripts/gate_mcp.py` - stdio MCP server: `approve` (permission gate), `ask_person` (inbox)
- `scripts/loopcore.py` - config, policy, inbox, journal, snapshots
- `templates/autoloop.yaml` - annotated starting config
- `templates/dashboard.html` - the run dashboard's page (`references/dashboard.md`)
- `tests/test_loop.py` - offline self-test with fake builder and critics: `uv run --script tests/test_loop.py`

State lives in `.autoloop/`: `state.json`, `journal.jsonl` (every permission decision, question,
round), `inbox/`, and `items/<item>/round-N/` with the builder prompt, stream log, advice,
validator results, critic verdicts and the feedback that became the next prompt.
