# Advisors, validators, critics

| | Advisor | Validator | Critic |
|---|---|---|---|
| Question | how should this be approached? | does it work, by program? | is it right, judged by someone else? |
| Runs | before a builder | after a builder, and at the end | on a plan (`approval.plan: critic`) and on the finished change |
| Authority | none | stops the item | blocking findings stop the item |
| Model | any; a stronger one pays off | none | another than the builder's: the same model misses the same faults |
| Sees | plan, open tasks, feedback | the worktree | plan, acceptance criteria, complete diff; never the builder's reasoning or notes |

## Validators

The loop first checks that the group's tasks are ticked, then the framework's own check, then `validators` in your order,
and stops at the first failure. Put the cheapest first.

- `at: round` (default): after every round. `at: end`: when all groups are finished; for slow ones such as benchmarks.
  `at: finalize`: after the final commands, before their commit.
- They run through the shell in `cwd`. `timeout` includes the time a command waits for a shared lock.
- Builders may run the same commands. A validator that leaves files behind should write them to `$TMPDIR`, which the
  loop empties after each step.

## Critics

Each needs `name`, `provider`, `focus` and `command`. The prompt arrives on stdin, or with `prompt: file` in the file
that replaces `{prompt_file}` in the command. Give each one narrow focus: two narrow critics find more than one broad one.
A good pair is *acceptance* (each criterion met, with evidence) and *correctness* (bugs, error paths, races, tests that test nothing).

- **Every change is reviewed.** A change larger than `review.part_chars` goes in parts. Binary, protected and excluded
  files are named in the report as not reviewed.
- **Later reviews cover what is new,** plus the critic's own open findings. It has to call each one resolved, open or
  withdrawn; one that it does not mention stays open.
- `blocking` (default high and medium) says which findings stop the item. A "pass" with a blocking finding does not
  pass. Other findings reach the builder as optional.
- An answer without usable JSON is never a pass. After `review.max_errors` such answers the item is parked.
- For a plan each critic gives a score. Every score has to reach `approval.pass_score`; they are not averaged, and the
  critics are not told the number.

## Levels

`review.rules` picks the level from paths and size, the heaviest match counting; without a match it is `normal`. A
critic can raise it, only the person can lower it (`level`). `review.levels` says how many critics a level gets and
whether they must be of different providers. A provider that is unavailable is waited for, not skipped.

## Advisors

`when: [plan]` advises the first round of an item, `[stuck]` the round after the same problem came back
`rounds.stall_after` times, `[every_round]` every round, which is expensive. The builder may deviate and notes why in the
decisions file.

## Waiting

A usage limit, an overloaded provider or a lost connection is waited out and is no attempt. The loop recognises these
in Claude Code's own output. For other tools add `wait_patterns` (regular expressions on their output), and
`person_patterns` for an expired sign-in.

## Commands of common tools

Check them against the installed version:
- Claude Code: `claude -p --model <other> --permission-mode plan --output-format stream-json --verbose` (the only format that
  shows a usage limit and its reset time; also reports tokens)
- Codex: `codex exec --sandbox read-only -`
- Gemini: `gemini -p ""`
