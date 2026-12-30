# Eval results

## 2026-12-30: the order check, with the skill vs no skill

Runner model: Claude Sonnet, one run per configuration and version of the text (n=1), prepared as `evals.json` says. The skill runner got the skill folder without `evals/`; the no-skill runner got only the project folder and the prompt. The `needs` lists, `check`, the record and commits were graded by script; the replies and verdicts by the author of the skill, not blind.

| Eval | With skill | No skill | Main difference |
|---|---|---|---|
| 1 first check | 8/9, then 9/9 | 6/9 | No skill left ambient occlusion waiting for the shadows, kept no record and gave a longer reply. The first skill run removed a need whose rework reason was written in the item; see below |
| 2 full check | 6/7, 6/7, then 7/7 | 6/7 | Both found the hidden foundation. The first skill run made the mistake of eval 1; the second widened a milestone and rewrote three Outcomes on a general approval; the third, after both fixes, offered those as decisions. No skill rewrote the three Outcomes |
| 3 judge proposals | 5/5 | 5/5 | Does not separate the two |

What this says: on ten items, which an agent reads in one go, the skill adds little. These evals guard its rules; they do not show its worth. The run below does.

## 2026-12-30: a real roadmap of 372 open items

A private roadmap, so neither it nor the Opus audit it is compared with is a fixture here, and a reader cannot repeat these rows. Sonnet, one run per row, on copies. These runs used the check that is now "The wide check".

| Run | Time | Result |
|---|---|---|
| Skill, day 1 | 8 min | Changed the needs of 13 items. Items waiting for that day's worst chokepoint: 245 to 129; the highest count on the roadmap went from 245 to 162, another item. It removed the same seven convenience needs that a separate full audit by Opus had found and this run could not see |
| Skill, day 2, after an unlinked foundation item was added | 8 min | Linked the foundation to one item that needs it, rejected two links that the audit had recommended, reversed nothing from day 1 |
| Skill, day 3, after an unlinked idea was added; the orchestrator started the critics | 9 min | Linked the idea to the item that makes its input, found that the idea repeats an existing item, proposed a split that frees up to 24 items, reversed nothing. The orchestrator got two reports, of about 10 and 15 lines |
| No skill, asked for a quick check | 4 min | Called the order sound, missed the chokepoint, and added four needs to one item for what it described as comforts |

The comparison is not exact: the no-skill copy had no git history and no archived changes. All three days ran on earlier versions of the text. The full check has not been run at this size.

## Changes that came from these runs

- A written rework reason now stands, and a doubt about it goes to the user. Before, "having to add to A later is not rework" let two runs argue such a need away. Eval 1 passed after the change.
- Foundation proposals go to a critic on the strongest model, because the Sonnet critic and the Opus audit disagreed on exactly those.
- Approval to fix the order does not cover a milestone's scope, a pin or the text of an item. The last expectation of eval 2 was added for this, and all runs were graded against it again.
- The daily check now judges only what changed; see below. Day 3 had started four agents and used about 315,000 tokens for one new idea.
- Not measured: more than three days in a row, and more than one run per cell. Evals 1 to 3 were not run again after the daily check was split from the checks in depth; their rules did not change.

## 2026-12-30: the daily check that judges only what changed

Sonnet, one run per row. Tokens are the total the harness reports per agent; starting one already costs about 50,000 of them.

| Case | Agents started | Tokens of the check | Result |
|---|---|---|---|
| Eval 5, nothing changed | none | none beyond the main agent's own | 4/4: no item opened, no file changed |
| Eval 4, one new item | 1, no critic | not measured | 5/5; it also needs `add-figures`, whose walk its proof uses |
| 372 open items, one new idea | 1, no critic | 77,000, in 83 seconds | Linked the idea to the two items that it uses, and found that it repeats an existing item |

## 2026-12-30: trigger evals

`trigger-evals.json`, one Sonnet run that saw the descriptions of the six model-invoked skills here (and the OpenSpec skills of its own environment): 12 of 12 right, six that should start the skill and six near misses.
