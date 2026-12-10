# Roadmap Configuration, Item Format, Ordering, and Gate Rules

## Contents

- Configuration
- Item file format (front matter, sections, skipped files)
- Milestones
- State model
- Change discovery
- Ordering rules
- Gate rules (`check`)

## Configuration (`roadmap/config.yaml`)

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `items_dir` | string | `roadmap` | Repo-relative folder holding item Markdown files. |
| `tracks` | string[] | `[]` | Allowed `track` values. When empty, any `track` value (or none) is accepted. |
| `wip_limit` | integer >= 1 | `2` | Maximum concurrent changes before `next` and `propose` block new work. Any other value is an `invalid-config` finding. |
| `wip_count` | string | `proposed+applying` | `proposed+applying` counts all open changes; `applying` counts only changes with at least one ticked task. Any other value, including a non-string such as `1`, is an `invalid-config` finding (the default is used meanwhile). |
| `milestones` | string[] | `[]` | Ordered milestone item ids, earliest priority first. Being listed here is what makes an item a milestone. |
| `pins` | `{id, reason}[]` | `[]` | Ordered pinned items. Each entry needs `id` and a non-empty `reason`. Never reordered silently. |
| `on_done` | string | `keep` | `keep` retains item files after archiving; `delete` lets `roadmap.mjs prune` delete non-milestone items derived `done`. Any other value, including a non-string such as `true`, is an `invalid-config` finding (the default is used meanwhile). |

## Item File Format (`<items_dir>/<id>.md`)

One Markdown file per item. The filename stem should match the front matter `id`.

### Skipped files

When loading items from `items_dir`, the script skips `inbox.md` and `README.md` (case-insensitive) and any file whose name starts with `_`. Use `_`-prefixed files for notes or drafts that should live beside items without being parsed as items. Any other `.md` file there must start with a front matter block, or `check` reports `invalid-frontmatter`.

### Front matter fields

- `id` (required): Lowercase kebab-case matching `/^[a-z0-9]+(-[a-z0-9]+)*$/`, at most 200 characters (OpenSpec's change-name limit), not `archive`, and not starting with a `YYYY-MM-DD-` date (OpenSpec archives such names without adding a date, so they would be confused with archive entries). Becomes the OpenSpec change name. Choose an id no archived change uses (see `archived-id-reuse`).
- `title` (required): Short human-readable summary; empty is a `missing-title` finding.
- `track` (optional): Workstream name; validated against `config.tracks` when that list is non-empty.
- `needs` (optional, default `[]`): Item ids that must be `done` before this item enters the frontier. Change it with `roadmap.mjs needs <id> --add/--remove <ids>`, which refuses unknown ids and cycles.
- `touches` (optional, default `[]`): Names of the areas the item changes: spec capabilities (as in `openspec/specs/<capability>/`), modules or paths, without whitespace. It records "these two change the same thing", which `needs` cannot: it never blocks an item and never enters the frontier rule. An open change touches its spec deltas plus its item's `touches`, so two open changes sharing a name are listed as an overlap (`status`, `specOverlaps` in `--json`, with `capabilities` for shared spec deltas and `touches` for names shared through a declared `touches`), and `next` ranks a ready item sharing nothing with an open change ahead of one that does and names the overlap of the item it suggests (`touchOverlaps` in `next --json`). Declare it while shaping, before any spec delta exists; after `propose` the deltas add to it. A malformed entry is an `invalid-touches` finding and is left out.
- `size` (optional): `xs`, `s`, `m`, `l`, `xl` (case-insensitive) or an integer `1`-`5`. Anything else is an `invalid-size` finding. Unsized items sort after sized ones on size tie-breaks.
- `state` (required): One of the typed states `idea | ready | parked | dropped`.
- `ref` (optional, used by `parked`): Git ref (branch, tag, or commit) holding parked work, verified with `git rev-parse --verify`. A ref starting with `-` is rejected by `park` and reported by `check` as `missing-ref`; it is never passed to git.
- `reason` (required for `parked` and `dropped`): Why the work was parked or dropped.
- `link` (optional): Tracker reference(s) for this item: a ticket key (`LIN-123`, `PROJ-42`, `acme/app#12`), a URL, or a list of them. Quote a bare GitHub number (`"#12"`): an unquoted `#` after a space starts a YAML comment. Links are shown on the board and in `next`, returned as `links` by `status --json`, `next --json`, and `seed --json`, and seeded into `proposal.md` as a `Tracker:` line at the end of `## Why`. Only `http(s)` URLs become clickable in the HTML board. Links are references only: nothing is fetched from or written to a tracker. Empty, whitespace-containing, or non-string entries are an `invalid-link` finding.
- `proposed_on` (written by `propose`): Local date `YYYY-MM-DD` on which `propose` created the change (`ROADMAP_TODAY=YYYY-MM-DD` overrides the date for tests). It records that `propose` created the change for this item, so a matching archived change marks the item `done`. The date itself is never compared with the clock or with archive dates (those come from other machines' local clocks), so time zones do not matter. This is safe because `propose` refuses an id that an archived change already uses: a stamped item can only match its own archive. A value that is not a real `YYYY-MM-DD` date is ignored (treated as missing) and reported as `invalid-proposed-on`. Do not hand-edit it, except to mark an old item as the same work as an existing archived change.

String values written by the script (`park`, `drop`, `propose`) are double-quoted with JSON escaping whenever they would otherwise read back as something other than the same string (for example `null`, `true`, `42`, empty, leading `-`, or containing `:` or `#`). Double-quoted values are decoded as JSON strings.

### Markdown sections and seeding

Regular items use four level-2 sections:

- `## Why` seeds `## Why` in the change's `proposal.md` and, with `title`, the `--description` of `openspec new change`.
- `## Outcome` seeds `## What Changes` in `proposal.md` and the one-line `--goal`.
- `## Proof` becomes the initial tasks handed to `openspec-propose` for `tasks.md`.
- `## Open questions` lists unknowns to resolve with `openspec-explore` during `shape` or during `openspec-propose`.

`roadmap.mjs seed <id> [--json]` prints the description, goal, proposal, first tasks, and open questions without creating anything.

## Milestones

An item is a milestone if and only if its `id` is listed in `config.milestones`; its file shape plays no part. A well-formed milestone has:

- Front matter with `id`, `title`, `state`, and a non-empty `needs` list.
- A body with only `## Outcome`.

A configured milestone with empty `needs` (it could never become done) or with any section other than `## Outcome` is a `milestone-shape` finding. Milestones are never proposed or pruned; a milestone is `done` when every id in its `needs` is `done`, unless it is typed `parked` or `dropped` (then it keeps that state). An active change named after a milestone does not make it `proposed` or `applying`; it is reported as `orphan-change` and counts toward WIP like any orphan. `status` (text and HTML) lists each configured milestone with its progress.

## State Model

- **Typed in front matter**: `idea`, `ready`, `parked`, `dropped`.
- **Derived, never typed**:
  - `proposed`: an active OpenSpec change `<id>` exists with 0 completed tasks.
  - `applying`: an active change `<id>` exists with at least 1 completed task (`completedTasks > 0` from `openspec list --json`, or `- [x]` in `tasks.md`).
  - `done`:
    - Regular item: no active change `<id>`, the item is not typed `parked` or `dropped`, it has a valid `proposed_on`, and an archived change matches `<id>` (named `<id>` or `YYYY-MM-DD-<id>`; the date is not compared).
    - Milestone: every id in `needs` is `done`.
- **Active state wins**: an active change makes a regular item `proposed` or `applying` whatever its typed state. That is why `park` and `drop` refuse while one exists.
- **Parked and dropped win over archives**: with no active change, a regular item typed `parked` or `dropped` keeps that state even when an archive would otherwise mark it `done`, so `prune` never deletes it.
- **Resuming parked or dropped work**: `park` and `drop` keep `proposed_on`. If the item's change was archived after that date, do not just set `state` back to `ready` or `idea`: the archive then marks it `done`, `propose` refuses it, and with `on_done: delete` `prune` deletes the file. Rename the item (a new id, no `proposed_on`) instead, since the old id now belongs to that archive. If the change was only deleted (no archive), setting `state: ready` and re-running `propose` is safe; `propose` re-stamps `proposed_on`.
- **Id reuse**: a regular item without a valid `proposed_on` whose id matches an archived change is not `done`; its derived state is its typed state, `check` reports `archived-id-reuse`, and `propose` refuses it.
- **Needs on non-items**: a `needs` entry that is not a roadmap item counts as `done` when an archived change matches it (for example an item already removed by `prune`).

## Change Discovery

- Active and archived changes come from one `openspec list --all --json` call, split on each entry's `archived` flag; archive entries match `<id>` or `YYYY-MM-DD-<id>`.
- If that call fails without an error diagnostic (for example an older CLI without `--all`), active changes come from `openspec list --json` and archived ones from the repo-local `openspec/changes/archive/` only; a `Warning:` on stderr says so. If `openspec list --json` fails too (for example it exceeds the 5-second timeout), the script falls back to repo-local files and warns, but `propose` and `prune` do not refuse.
- A folder that `openspec list --json` marks with `nested` (it only wraps nested change folders, which OpenSpec does not support) is not a change: it holds no WIP slot, derives no item state, and `check` reports it as `nested-change-directory`.
- If the CLI reports an error diagnostic (for example an unregistered store or no OpenSpec root), the script falls back to repo-local files, prints a `Warning:` on stderr for `status`, `next`, and `check`, and `propose` and `prune` refuse.
- `propose` finds the new change's directory with `openspec status --change <id> --json` (`artifactPaths.proposal.resolvedOutputPath`, `changeRoot`, or `planningHome.changesDir`), then with `change.path` from `openspec new change --json`, and falls back to `openspec/changes/<id>` only when the CLI reports no path. If that fallback folder does not exist, it says the location is unknown instead of guessing. This matters when OpenSpec 2.x stores changes in a planning home outside the repository.
- Before creating a change, `propose` runs `openspec instructions create --json`: it refuses when `root` is null (it never lets OpenSpec create a root as a side effect) or `lifecycleError` is present, refuses `change.create.before` actions unless `--force` confirms they were handled, and leaves `proposal.md` unwritten when `change.create.completed` actions must run first.
- Without a working `openspec` CLI the script scans only `openspec/changes/` and `openspec/changes/archive/` in the repository, so changes in other planning homes or stores are not seen; it prints a `Warning:` saying so.

## Ordering Rules (`next` and `status`)

1. **Hard constraints (`needs`)**: the **frontier** is the set of non-milestone items with effective state `ready` whose `needs` are all `done`, excluding items `propose` would refuse (an invalid id, or `archived-id-reuse`). Those appear under Blocked and in `next --json` as `notProposable`.
2. **Pins first**: unfinished pins appear first in config order with their `reason` and readiness. The first pin in the frontier is the top suggestion; blocked pins are shown with their unmet `needs`.
3. **Frontier sort order**:
   1. Serves the earliest unfinished milestone in `config.milestones` (transitive reverse-`needs` reachability over remaining non-dropped items).
   2. Shares no `touches` name with an open change (its spec deltas or its item's `touches`). An item that does is still in the frontier, only ranked after.
   3. Starts the longest remaining dependency chain of unfinished, non-dropped, non-milestone items.
   4. Unblocks the most remaining unfinished, non-dropped, non-milestone items. `next` says how many of those are still `idea` items, because their `needs` are often guesses from a skeleton and may change when they are shaped.
   5. Has the smaller `size` (`xs` < `s` < `m` < `l` < `xl` < unsized; `1`-`5` map to `xs`-`xl`).
   6. Has the lexicographically smaller `id`.
4. **Work-in-progress cap**: when the active count reaches `wip_limit`, `next` lists the active items and recommends nothing, and `propose` exits 1.

## Gate Rules (`check`)

`check` exits non-zero on any finding and prints `<file>:<line>: <rule>: <message>`.

| Rule | Reported when |
| --- | --- |
| `invalid-frontmatter` | An item file in `items_dir` does not start with a `---` line or has no closing `---`. Add front matter, or rename notes to `_*.md` so they are skipped. |
| `invalid-id` | `id` is missing, `archive`, not kebab-case, longer than 200 characters, or starts with a `YYYY-MM-DD-` date. |
| `duplicate-id` | Two item files share an `id`. |
| `missing-title` | `title` is missing or empty. |
| `invalid-link` | `link` is empty (including an unquoted `#12`, which YAML reads as a comment), an empty list, or has an entry that is not a string or contains whitespace. |
| `invalid-touches` | `touches` is not a list, or has an empty entry or one that contains whitespace. The entry is left out of overlaps. |
| `invalid-state` | `state` is derived (`proposed`, `applying`, `done`) or unrecognized. |
| `invalid-size` | `size` is present but not `xs`/`s`/`m`/`l`/`xl` (case-insensitive) or an integer `1`-`5`. |
| `invalid-track` | `track` is not in a non-empty `config.tracks`. |
| `unknown-need` | A `needs` entry is neither a roadmap item nor an archived change. |
| `active-unmet-needs` | An item has an active change while one of its `needs` is not `done` (a change proposed by hand or imported ahead of its needs). One finding per unmet need, on its `needs` line. |
| `dependency-cycle` | `needs` edges form a cycle (path printed, e.g. `a -> b -> a`). |
| `missing-reason` | `parked` or `dropped` without a non-empty `reason`. |
| `missing-ref` | `ref` does not resolve in git, or starts with `-`. |
| `parked-with-open-change` | Typed state is `parked` or `dropped` while an active change `<id>` exists. |
| `unstamped-open-change` | An item has an active change but no `proposed_on` (made by hand, or imported before `import` stamped it), so archiving the change would not mark it `done`. The message gives the date to add: the change's `created` date from its `.openspec.yaml`, else today. `import` stamps such items itself. |
| `invalid-proposed-on` | `proposed_on` is not a real `YYYY-MM-DD` date; the value is ignored. |
| `archived-id-reuse` | An item without a valid `proposed_on` has an id used by an archived change. Message: `id '<id>' is already used by archived change '<archive-name>'; rename this item (or add proposed_on: <date> if it is the same work)`. Reported on the `id` line. |
| `orphan-change` | An active change has no matching regular item (including a change named after a milestone). Reported on the repo-local change folder, or on the config file when the change lives outside `openspec/changes`. |
| `nested-change-directory` | `openspec list --json` lists a folder that only wraps nested change folders (unsupported by OpenSpec). Reported on the repo-local folder, or on the config file. It takes no WIP slot. |
| `wip-limit` | The active count exceeds `wip_limit` under `wip_count`. |
| `invalid-milestone` | A `config.milestones` id has no item file. |
| `milestone-shape` | A configured milestone has empty `needs` or sections other than `## Outcome`. |
| `invalid-pin` | A pin lacks an `id`, names an unknown item, or has no `reason`. |
| `invalid-config` | `wip_limit` is not an integer >= 1, `wip_count` is not the string `proposed+applying` or `applying`, or `on_done` is not the string `keep` or `delete` (non-string values such as `1` or `true` included). |
