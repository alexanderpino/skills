# Files for other programs

Read this when something outside the loop, such as a status line or a page of your own, has to show a run.

`.autoloop/status.json` is written at every step and every 30 seconds while the loop runs, always as a whole. `schema`
is 1 and goes up when a field changes its meaning or goes away; new fields can be added without that.

| Field | Meaning |
|---|---|
| `state` | `running`, `waiting` (only for a limit or a connection) or `stopped` |
| `written`, `written_unix` | when; more than three minutes ago while not `stopped` means that the loop may have died |
| `message` | why the run ended |
| `needs_person` | open requests, most urgent first: `id`, `kind` (`approval`, `person_task`, `parked`, `question`, `permission`), `item`, `text`, `since`, `assumed` |
| `now` | `item`, `title`, `step`, `group`, `since`, or null |
| `waiting` | per item: `for` (provider or command), `until`, `reason` |
| `next` | unfinished items in order: `item`, `title`, `step`, `rounds`, `worked_s`, `cost_usd`, `blocked` (why it cannot start), `parked` (reason) |
| `done` | as `next`, with `branch`, `base`, `commit`, `merged` |
| `notes` | such as a large Docker disk file or a folder that is still in use |

`.autoloop/metrics.jsonl` has one line per agent call and command: `item`, `step`, `kind`, `name`, `provider`, `model`,
`at`, `worked_s`, `suspended_s` (the machine slept), `free_gb_before` and `_after`, `code`, `timeout`, `tokens_in`,
`tokens_out`, `cost_usd`. Null means that the tool did not report it, not zero.
