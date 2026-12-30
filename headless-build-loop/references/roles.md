# Advisors, validators, critics

Three roles with separate jobs. Mixing them is the usual way such loops go wrong: a reviewer who
also decides, or a judge who saw the author's reasoning.

| | Advisor | Validator | Critic |
|---|---|---|---|
| Question it answers | how should this be approached? | does it mechanically work? | is it right, judged by someone else? |
| Runs | before the builder | after the builder | after all validators pass |
| Output | free text, capped | exit code + output tail | JSON verdict + findings |
| Authority | none: input only | hard gate | gate for blocking severities |
| Model | any; a stronger one pays off | none | must differ from the builder |
| Sees | plan, feedback, changed files | the working tree | plan, acceptance criteria, changed files - not the builder's transcript |

## Advisors

`when` selects the moments:
- `plan`: first build round of each item (and again after a prepare round, now with a task list)
- `stuck`: once per stall fingerprint, before the loop gives up
- `every_round`: every round; costly, use sparingly

Advice is put in the builder prompt under "Advice (input, not orders)". The builder records in
DECISIONS.md where it deviates. An advisor that fails is reported inside the advice and does not
stop the round.

## Validators

Built in per item, always on:
- `tasks-complete`: every checkbox in the item's task list is ticked (section-scoped for checklists)
- `<kind>-validate`: the framework check, e.g. `openspec validate <name> --strict --no-interactive`
- `plan-prepared` (prepare rounds only): the task list exists and has at least one task

Yours (`validators:`) run through the shell from `cwd`, in order, each with a timeout. The builder
may run them verbatim even when they contain `;` or `&&`. Critics only run when all validators pass,
so cheap mechanical failures never cost a review.

## Critics

Each critic gets one prompt on stdin and must answer with one fenced JSON block:

```json
{"verdict": "pass|fail",
 "findings": [{"severity": "high|medium|low", "title": "", "where": "file:line",
               "evidence": "", "fix": ""}]}
```

- `blocking` (default `[high, medium]`) decides which severities stop completion; the verdict
  alone does not. A "pass" with a blocking finding is treated as blocking.
- Unknown severity counts as `high`. Missing JSON, non-zero exit or timeout counts as one high
  finding "critic unavailable" and blocks.
- Non-blocking findings still reach the builder, marked optional.
- Give each critic one narrow `focus`. Two narrow critics catch more than one broad one.
- Recommended pair: `acceptance` (each criterion met with evidence, nothing on the must-not list
  happens) and `correctness` (bugs, error paths, races, hollow tests).

## Stall detection

A round's fingerprint is the set of failing validators (with their open tasks) plus the titles of
blocking findings. Progress (fewer open tasks, other findings) resets the counter. When it has not
changed for `stall_after` rounds, `stuck` advisors are consulted once; if the next round still has
the same fingerprint, the item stops as `stalled`.

## CLI notes

Every advisor/critic command gets its prompt on stdin. Verify per version:
- Claude Code: `claude -p --model <other> --output-format text` (add `--tools ""` for review-only)
- Codex: `codex exec --sandbox read-only -` (`-` reads stdin)
- Gemini: `gemini -p ""` (stdin is appended to the prompt)
