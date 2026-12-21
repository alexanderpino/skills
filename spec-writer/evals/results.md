# Eval results

## 2026-12-21: with the skill vs no skill

Runner model: Claude Sonnet 5.5, one run per configuration (the protocol in
`evals.json` asks for three; this is n=1). Each runner saw only its own folder
with the prompt and fixtures; the no-skill runner saw no skill text, expected
output or expectations. A separate grader (Claude Opus 5.5) graded the twelve
outputs blind, as A/B pairs in random order, and ran the mechanical checks.

| Eval | With skill | No skill | Main difference |
|---|---|---|---|
| 1 refunds, first turn | 7/7 | 3/7 | No skill: seven batched questions, no scenario. Skill: one mirrored scenario, one question with a proposal. |
| 2 harden-login (OpenSpec) | 9/9 | 5/9 | No skill rewrote `proposal.md` and `tasks.md`, hid guesses in HTML comments and never called the delta a draft. Skill: delta only, 20 `[proposed]` markers, says it is a draft. Both validate `--strict` with no issues and archive on a copy. |
| 3 webhook epic | 9/9 | 6/9 | No skill: storage words in Then lines, no rows on the limits, slices that depend on each other. |
| 4 order-rules audit | 5/6 | 5/6 | Skill missed "options for the 24h/48h conflict"; see below. |
| 5 suspicious login | 5/5 | 2/5 | No skill: no scenario, six questions, asks both whether and how to lock. |
| 6 pause subscription, draft | 6/7 | 2/7 | No skill: Markdown prose, no Gherkin, no markers. Skill left values unmarked inside steps and Examples rows. |
| **Total** | **41/43** | **23/43** | |

Follow-ups from this run:
- Eval 4: the expectation asked for resolution options in the first reply,
  which contradicts the skill's audit rule (a one-line gap list without
  options; options once the user picks a gap). The expectation now checks the
  skill's rule instead; the no-skill run still fails "asks which gap first".
- Eval 6: `SKILL.md` now says to mark a proposed value in rule sentences,
  steps, Examples rows and message texts alike. A re-run with the skill
  (n=1) marked every proposed limit, period and pause length, 31 markers in
  the Gherkin; only test data such as `"sub_1"` stayed unmarked.
