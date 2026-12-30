# Run dashboard

A page the person keeps open to see the run at a glance: **who** is doing **what** right now, what is **done**
(only what still matters), and what **comes** next. You, the orchestrating session, own it and keep it current; the
loop does not write it.

## Shape

Three datasets, one row per thing, each a small JSON array:

| Dataset | One row per | Columns |
|---|---|---|
| `work` | role | `who` (name), `model`, `doing` (what it does now, one sentence), `status` (`active`, `waiting` or `stuck`), `since` (local time it entered that status) |
| `progress` | work item | `item` (item id), `phase` (outcome or what is happening), `done` (ticked tasks), `total` (tasks) |
| `log` | event | `kind` (`done` or `next`), `when`, `what`, `result` (for `next`: who it waits on) |
| `activity` | recently changed file | `time` (local, minutes), `file` (project-relative), newest first, the last eight |

A builder ticks a task only when a whole block is done, so between ticks the page would look idle while the builder
works. `activity` keeps the builder's work visible: the files it changed, from `git status` and each file's write
time, and the count of changed files beside the ticked count. The builder's own stream log is written only when its
round ends, so the working tree is the live signal.

The page's words go in the person's language (set `lang` in `dash/meta`); the column names may stay as they are. The page
(`templates/dashboard.html`) shows, top to bottom: one sentence with the active-role count and the current item's
ticked/total, a card per role with a status pill, a bar per item, then two tables, done and coming. It is
written to the Data artifact type's one-writer rule: fixed words in the HTML, everything the data decides in empty
`data-draw` elements, every value marked with its dataset.

## Where each value comes from

- **Roles** from `autoloop.yaml`: the builder (`builder.model`), each advisor, each critic, plus yourself as
  orchestrator. Status from the current round: the builder is `active` while a round runs; critics are `waiting` until
  every validator passes in a round, then `active`; an advisor is `active` only while its call runs. An item that
  ended `stalled`, `max_rounds` or in an error makes the builder `stuck`.
- **Rounds** from `.autoloop/items/<item>/round-N/` (the highest N) and the outcome from `.autoloop/state.json`.
- **Progress** from each item's task list: `- [x]` lines over all checkbox lines.
- **Done**: finished items with their outcome, and results the person acts on (a gate that went green, a finding
  that changed the plan). **Comes**: the remaining roadmap items, open inbox questions and permission requests
  (`autoloop.py inbox`), and steps waiting on the person (review, merge, archive).

**Relevance** governs the done table: drop a row once nothing the person decides depends on it. The person wants
the current picture, not the history; `journal.jsonl` and `REPORT.md` keep the history.

## Building it

1. Run the Artifact tool's `quickstart` with intent `other` and start from the **Data** type it names (`type_url`,
   a title, `auto_open: "after_first_write"`). Follow the instructions that result carries.
2. Write the three JSON files, upload each as an asset (one JSON file per Artifact call, `asset: true`), and
   point a file dataset at each upload with `fixed: true`, `updated` and `edit` set.
3. Write `dash/meta` (title, `lang`) and `files/index.html` from `templates/dashboard.html` in one batch.
4. Read `data/users/me/check` until it says `passed`.

## Keeping it current

Watch the run and update when its state changes: a new round directory, a change in the ticked count, the changed
files or the newest write time. Check every five minutes, so the page never looks idle for longer while the builder
works:

```bash
P="<project>"; I="$P/.autoloop/items/<item>"; prev=""
while true; do
  changed=$(git -C "$P" status --porcelain --untracked-files=all | grep -v -E ' (DECISIONS\.md|autoloop\.yaml|\.autoloop/)')
  newest=$(echo "$changed" | cut -c4- | while read f; do [ -f "$P/$f" ] && stat -c %Y "$P/$f"; done | sort -rn | head -1)
  cur="rounds=$(ls -d "$I"/round-* 2>/dev/null | wc -l) ticked=$(grep -c '^- \[x\]' "<task list>") changed=$(echo "$changed" | grep -c .) newest=$newest"
  [ "$cur" != "$prev" ] && echo "$(date +%H:%M) $cur" && prev="$cur"; sleep 300
done
```

Rebuild the JSON from the live state with one script rather than by hand (roles, counts and activity from the
sources above), so each update is: run it, upload the changed files, update their datasets.

Run it as a background monitor and re-arm it while the run lasts. On each event: rewrite the changed JSON, upload
it, and `update` the dataset's `source.url`, `updated` and `edit` with `if_version` from your last read. Update the
role cards when a role starts or stops, the bars when a count moves, the tables when something lands or stops
mattering. After each update read `check`.

The person sees the live page; tell them its link once, and that it is private until they share it.
