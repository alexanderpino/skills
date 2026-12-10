# Templates and Adoption Snippet

## Contents

- `roadmap/config.yaml`
- Regular item
- Milestone item
- Parked or dropped front matter
- `roadmap/inbox.md`
- Seeded `proposal.md`
- Handoff prompt for `openspec-propose`
- Repository agent-instructions snippet

## `roadmap/config.yaml`

```yaml
items_dir: roadmap
tracks: []
wip_limit: 2
wip_count: proposed+applying
milestones: []
pins: []
on_done: keep
```

`wip_limit` must be an integer >= 1. List milestone ids under `milestones`; an item is a milestone only if it is listed there.

## Regular Item (`roadmap/<id>.md`)

```markdown
---
id: replace-with-kebab-id
title: Short imperative summary of the item
track: core
needs: []
touches: []             # optional: spec capabilities or modules it changes; never blocks
size: s
state: idea
link: LIN-123            # optional tracker ticket key or URL; a list is also allowed
---

## Why

State the problem or opportunity in 1-3 sentences.

## Outcome

- Describe what changes externally or structurally when this lands.

## Proof

- Automated test or verification command proving the outcome works.

## Open questions

- Any unresolved scope or design question to settle before marking `state: ready`.
```

Leave `proposed_on` out of new items. `roadmap.mjs propose <id>` adds `proposed_on: YYYY-MM-DD` after it creates the change, and only a stamped item is derived `done` from a matching archived change. Pick an `id` that no archived change already uses; otherwise `check` reports `archived-id-reuse`.

`size` accepts `xs`, `s`, `m`, `l`, `xl` (any case) or an integer `1`-`5`.

## Milestone Item (`roadmap/<milestone-id>.md`)

```markdown
---
id: v1-milestone
title: First usable end-to-end workflow
needs:
  - first-item-id
  - second-item-id
state: ready
---

## Outcome

Users can complete the core workflow end to end with automated verification passing.
```

Add the id to `config.milestones` as well; that list, not the file shape, makes it a milestone. Keep `needs` non-empty and the body to `## Outcome` only, or `check` reports `milestone-shape`. Milestones are never proposed.

## Parked or Dropped Front Matter Examples

Run `park` or `drop` only after the active change for the id is gone; both commands refuse while it exists. Delete the change folder after its work and artifacts are committed to the ref, rather than archiving it: archiving merges unfinished spec deltas into the main specs. A typed `parked` or `dropped` state still wins over an archive if one exists.

```yaml
---
id: background-sync
title: Periodic background sync worker
needs: []
size: m
state: parked
ref: wip/background-sync
reason: Waiting on storage locking design before resuming
---
```

```yaml
---
id: legacy-xml-import
title: Import legacy XML exports
needs: []
size: l
state: dropped
reason: "Superseded by CSV importer: zero remaining XML consumers"
---
```

The script writes values that contain `:` or `#`, or that would otherwise read back as a non-string, in double quotes, as in the `reason` above.

## `roadmap/inbox.md`

```markdown
# Roadmap Inbox

<!-- Capture raw ideas cheaply, one bullet line per idea. Shape an idea into an item file (roadmap/<id>.md) before proposing it. -->
```

## Seeded `proposal.md`

`propose` writes this into the change directory that `openspec status --change <id> --json` (or `openspec new change --json`) reports (`openspec/changes/<id>/` for a repo-local change). Preview it with `roadmap.mjs seed <id>`. It holds only the sections the item can seed; the schema's other proposal sections (for spec-driven: `## Capabilities` and `## Impact`) are completed during the handoff. When the project has `change.create.completed` lifecycle actions, `propose` leaves this file for you to write after those actions.

```markdown
# Proposal: <title>

## Why

<seeded from item ## Why>

Tracker: <link, link>        (only when the item has a link)

## What Changes

<seeded from item ## Outcome>
```

## Handoff Prompt for `openspec-propose`

After `roadmap.mjs propose <id>` succeeds, hand off with wording like this. The explicit "continue" matters: `openspec-propose` otherwise asks whether to continue the existing change or create a new one. The proposal step matters too: `openspec status` only checks that `proposal.md` exists, so without it `openspec-propose` treats the seeded file as finished and never reads the proposal template.

```text
Continue the existing OpenSpec change `<id>`; do not create a new change or run `openspec new change` again.
- First run `openspec instructions proposal --change <id> --json` and complete proposal.md against its template and instruction (for spec-driven: add `## Capabilities` with new and modified capabilities, and `## Impact`), keeping the seeded `## Why` and `## What Changes`.
- Draft the remaining artifacts the schema defines (for spec-driven: specs, design.md, tasks.md).
- Turn these Proof bullets into the initial tasks: <## Proof from the item>
- Resolve these open questions, or record the assumption you made: <## Open questions from the item>
```

## Repository Agent-Instructions Snippet (Printed by `init`, Not Auto-Applied)

This block is identical to the `ADOPTION_SNIPPET` constant in `scripts/roadmap.mjs`; a test keeps them in sync, so change both together.

```markdown
## Roadmap and OpenSpec Rules

1. Propose an OpenSpec change only when its roadmap item is next (confirmed via the roadmap `next` and `check` commands under the WIP limit); capture future ideas in `roadmap/inbox.md` instead of creating change folders early.
2. Archive the OpenSpec change in the pull request that merges it, recording any manual post-merge checks or follow-ups as new roadmap items.
```
