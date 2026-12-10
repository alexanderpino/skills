---
name: openspec-roadmap
description: Manage a plain-file backlog and dependency-ordered roadmap on top of OpenSpec, feeding shaped items into OpenSpec changes under a work-in-progress cap (default 2). Use when the user asks where the project stands or what to work on next; wants to turn a product goal ("I want to build X", "make a roadmap for Y") into a roadmap skeleton; wants to triage new ideas; or wants to init, view, check, add, shape, propose, park, or drop roadmap items in an OpenSpec repository. Do NOT use for a single OpenSpec change outside a roadmap (use the OpenSpec skills directly) or to manage tickets in Jira, Linear, or GitHub Issues; the roadmap complements a tracker (items can `link` to tickets) but does not replace or sync with one.
---

# openspec-roadmap

Keep a git-tracked roadmap of one Markdown file per item and feed items into OpenSpec under a work-in-progress cap (default 2). Derive `proposed`, `applying`, and `done` from OpenSpec changes rather than typing them, so the roadmap cannot drift from the repository.

Teams with a tracker keep intake and visibility there and use the roadmap only to sequence what becomes an OpenSpec change. An item's optional `link` (ticket key or URL) ties the two together; the script never calls a tracker API, so ticket status is not synced.

## Requirements

- Node.js and the OpenSpec CLI (2.x or later) on `PATH`, run from the repository root. On Windows the script finds npm's or pnpm's `openspec.cmd` shim and runs its `bin/openspec.js` with Node directly, without a shell; if OpenSpec lives somewhere unusual, set `ROADMAP_OPENSPEC_BIN` to its executable, `.cmd` shim, or `bin/openspec.js`.
- The OpenSpec-generated skills `openspec-explore`, `openspec-propose`, `openspec-apply-change`, and `openspec-archive-change`. If one is missing, drive the `openspec` CLI directly (`openspec status --change <id> --json`, `openspec instructions <artifact> --change <id> --json`) and tell the user which skill is absent so they can run `openspec update`. For archiving without the skill, see "Apply, archive, prune".

## References

- `references/item-format.md`: config fields, front matter (including `proposed_on` and `link`), milestones, skipped files, state derivation, ordering, and every `check` rule.
- `references/templates.md`: config, item, milestone, inbox, seeded proposal, handoff prompt, and the agent-instructions snippet.
- `references/planning.md`: building a skeleton from a goal (interview, lenses including domain events, optional agent panel, critic pass, plan JSON for `import`), triaging new ideas, and the duplicate/overlap/contradiction checklist.

## Commands

Run the zero-dependency script from the repository root (`<skill-dir>` is the folder holding this file):

```bash
node <skill-dir>/scripts/roadmap.mjs <subcommand> [options]
```

`status` and `next` accept `--json`; prefer it whenever you parse output instead of showing it. `status --json` has `groups` (one id list per board group; `ready` is the ranked frontier), `milestones` (with `doneNeeds`/`totalNeeds`), and `active`; `next --json` has `active` (items and orphan changes holding WIP slots) and `notProposable`. `status --json` also has `specOverlaps` (active changes that modify the same spec capability). `--repo <path>` points the script at another repository root.

A `Warning:` line on stderr means OpenSpec was not fully consulted, so the derived states may be wrong. Show it to the user. Causes:

- No `openspec` CLI found (on `PATH`, or at `ROADMAP_OPENSPEC_BIN`): only repo-local changes are seen, and `propose` cannot create a change. If OpenSpec is installed, point `ROADMAP_OPENSPEC_BIN` at it.
- The CLI could not resolve the OpenSpec root (for example an unregistered store): `propose` and `prune` refuse.
- `openspec list --all --json` failed but `openspec list --json` worked (older CLI): archives are read from the repo only.
- Both list calls failed or timed out (5 s): only repo-local changes are seen.

Only the root error makes `propose` and `prune` refuse. In the other cases, confirm the open changes with `openspec list` before proposing, because WIP may be undercounted.

### `init`

1. Run `roadmap.mjs init`; it creates `roadmap/config.yaml`, `roadmap/inbox.md`, and an example `idea` item.
2. Show the printed agent-instructions snippet. Apply it to `AGENTS.md`/`CLAUDE.md` only if the user asks, since those files belong to the team.

3. Run `roadmap.mjs check`. In a repository that already has OpenSpec changes, expect `orphan-change` (and maybe `wip-limit`) for them: report them and offer to create an item per change. Never delete or archive existing changes to get a clean check.
4. If the roadmap predates `proposed_on`, follow "Upgrading an existing roadmap" below.

Done when: `roadmap/config.yaml` exists and `check` exits 0, or its only findings concern pre-existing changes and have been reported to the user. For a new project, continue with "Plan a skeleton".

### `status`

1. Run `roadmap.mjs status` and show the board (`--json` for parsing).
2. For an HTML board, run `roadmap.mjs status --format html` and write it to stdout or a temp file outside the repository (for example under `$TMPDIR`). Do not commit it: the board is derived and goes stale on the next change. `--format mermaid` prints the dependency graph (an arrow points from a need to the item needing it; a need that is only an archived change is drawn as done) for discussing order with the user. A team that wants the graph in the repository commits it as a block of a Markdown file instead: `--write <file>` puts it between `<!-- roadmap-diagram:begin -->` and `<!-- roadmap-diagram:end -->` (paths relative to the repository root), and `--check <file>` exits 1 when that block is missing or stale, for a hook or CI. The block goes stale when a change is proposed, gets its first ticked task or is archived, or an item changes, so pair it with a check.
3. If the board (text or HTML) or `specOverlaps` in `--json` lists an overlap between active changes (a shared spec delta, or a name shared through a declared `touches`), point it out: those changes edit the same thing and should be sequenced.

Done when: the user has seen every group (applying, proposed, ready, blocked, idea, parked, done, dropped) and milestone progress.

### `next`

1. Run `roadmap.mjs next` (or `--json`).
2. Present pins with their reasons first, then the suggested item and its rule breakdown. If the WIP cap is reached, show the active items instead (`active` in `--json`). Mention any ready item listed as not suggested (`notProposable`): `propose` would refuse it, so it needs a rename or `check` fix first.
3. Ask the user to confirm before `propose`; `next` only recommends.

Done when: the user has a suggestion with reasons, or knows which active items block new work.

### `check`

1. Run `roadmap.mjs check`; each finding prints as `<file>:<line>: <rule>: <message>`.
2. Report every finding. A non-zero exit means the roadmap is inconsistent; use `check` to validate the roadmap in CI and before `propose`. Rules are listed in `references/item-format.md`.

Done when: `check` exits 0, or every finding has been reported to the user.

### `add "<idea>"`

1. Scan the existing titles (`status --json`). If one looks like the same idea, mention it in one line and add the idea unless the user objects. Keep capture cheap: the full comparison happens at triage and shaping.
2. Run `roadmap.mjs add "<idea>"`; it appends one line to `roadmap/inbox.md`.
3. Leave it there: no item file and no change folder until the idea is shaped.

Done when: the idea appears as a new line in `roadmap/inbox.md`.

### Shape an item (agent workflow, no subcommand)

There is no `roadmap.mjs shape`; shaping is editing done by the agent, previewed with `roadmap.mjs seed <id>`.

1. Start from an inbox line or an existing `<items_dir>/<id>.md` in state `idea`. Pick a lowercase kebab-case `<id>` (at most 200 characters, not `archive`, `readme`, or `inbox`, which are skipped as non-item files, and not starting with a `YYYY-MM-DD-` date) that no archived change already uses.
2. Run the hygiene checklist in `references/planning.md` (duplicates, overlap, contradictions, previously dropped, already built) and present what you find before writing.
3. If problem, scope, or approach is vague, use `openspec-explore` first to investigate without writing code.
4. Write `<items_dir>/<id>.md` from the item template with `## Why`, `## Outcome`, `## Proof`, `## Open questions`, and remove the inbox line. Set dependencies with `roadmap.mjs needs <id> --add <dep>`: an item needs another when it cannot be built or proven without what that one delivers, including what its implementation calls or reads, not only what its outcome names. Declare what it changes (spec capabilities, modules) as `touches: [...]` in the front matter, so `next` and `status` see an overlap with open work before any spec delta exists; `touches` never blocks. Attach the item to a milestone (`needs <milestone> --add <id>`) only if that milestone's outcome cannot be reached without it.
5. Set `state: ready` only when Why, Outcome, and Proof are concrete and no blocking question remains.
6. Run `roadmap.mjs seed <id>` to preview the description, goal, and proposal that `propose` would create.

Done when: the item file exists, `seed <id>` prints a sensible proposal, and `check` reports nothing for this item.

### Plan a skeleton from a goal (agent workflow + `import`)

Use when the user describes what they want to build. Follow `references/planning.md`:

1. Gather the goal, users, first usable outcome, non-goals, and constraints; reuse a PRD or requirements document if one exists. For an existing codebase, read `openspec/specs/` first.
2. Choose a lens (walking skeleton by default; domain events for process-heavy domains, with the events supplied by the user) and decompose into milestones plus coarse `idea` items. Detail only the first milestone. Use a panel of subagents only if the user asks or the goal is large and unfamiliar.
3. Run the critic pass, write the plan JSON to a temp file, and run `roadmap.mjs import <plan.json> --dry-run` until it is valid.
4. Show the skeleton to the user; after confirmation run `roadmap.mjs import <plan.json>` and `roadmap.mjs check`.

Done when: `import` succeeded, `check` exits 0, and the user has seen the skeleton. Treat it as provisional: new ideas enter through `add` and triage.

### Triage new ideas

When the inbox has grown or the user asks where an idea fits, follow "Folding in new ideas" in `references/planning.md`: compare each idea with the roadmap using the hygiene checklist, propose merge / shape / attach / new milestone / later / drop for each, and apply only what the user confirms.

Done when: each reviewed inbox line has a decision and `check` exits 0.

### `needs <id> --add <ids> | --remove <ids>`

Change an item's or milestone's dependencies (comma-separated ids) instead of hand-editing YAML lists. It refuses unknown ids, self-dependencies, cycles, and leaving a milestone without needs.

Done when: the command printed the new `needs` list.

### `propose <id>`

1. Run `roadmap.mjs check` and report all findings to the user. Resolve only findings about this item. Do not delete or edit other changes or items to get a clean check; those belong to other work.
2. Run `openspec instructions create --json` (OpenSpec's project check). If `root` is null or `lifecycleError` is present, report it and stop. Handle any `lifecycle.before` actions now, following `lifecycle.handling`.
3. Optionally run `roadmap.mjs seed <id>` as a dry run.
4. Run `roadmap.mjs propose <id>` (add `--schema <name>` only if the user asked; add `--force` only after handling `lifecycle.before` actions, which it otherwise refuses on). It refuses unless the item is `ready`, not a milestone, all `needs` are `done`, the WIP cap has room, the id is valid and not used by an archived change (`archived-id-reuse`), and OpenSpec reports a root. On success it runs `openspec new change`, stamps `proposed_on: YYYY-MM-DD` into the item, resolves the change directory (`openspec status --change <id> --json`, then the path `openspec new change --json` printed), and writes the seeded `proposal.md`.
5. If the output says `proposal.md was NOT written yet`, handle the listed `change.create.completed` actions first, following the printed `Handling:` text (offer a `suggest` action by the printed title and `Description:`), then write `proposal.md` from `seed <id>` at the printed path.
6. If it exits 1 after saying the change `WAS created`, never re-run `propose`; follow the message:
   - `writing proposal.md ... failed` or `location could not be determined`: write `proposal.md` from `seed <id>` at the reported path, or find the change with `openspec status --change <id>` first. `proposed_on` is already stamped unless the message says otherwise.
   - `stamping proposed_on ... failed`: `proposal.md` exists; add the printed `proposed_on: <date>` line to the item by hand.
7. Hand off to `openspec-propose` with an explicit instruction to CONTINUE the existing change `<id>` (otherwise it asks whether to continue or create a new one). Because `proposal.md` already exists, `openspec status` reports it done and `openspec-propose` would skip its template: tell it to complete `proposal.md` against `openspec instructions proposal --change <id> --json` first (for spec-driven, add `## Capabilities` and `## Impact`), keeping the seeded Why and What Changes, then draft the remaining artifacts, turn `## Proof` into the initial tasks, and resolve `## Open questions`. See `references/templates.md` for the handoff text.

Done when: `openspec status --change <id>` lists the change, the item has `proposed_on`, and `openspec-propose` has drafted the remaining artifacts.

### `park <id> --ref <git-ref> --reason "<why>"` and `drop <id> --reason "<why>"`

Both refuse while an active OpenSpec change `<id>` exists, because that change keeps the item `applying` and holding a WIP slot.

1. For `park`, commit the work to `<git-ref>`, including the change's artifacts: if `openspec status --change <id> --json` shows a `changeRoot` outside the repository, copy those files into the repository first. Push only if the user confirms. Refs starting with `-` are rejected.
2. With the user's agreement, delete the change folder for `<id>`. Do not archive unfinished work: archiving merges its spec deltas into the main specs. (If it was archived anyway, a typed `parked` or `dropped` state still wins over the archive.)
3. Run `roadmap.mjs park <id> --ref <git-ref> --reason "<why>"` or `roadmap.mjs drop <id> --reason "<why>"`. The reason is recorded so the decision stays visible rather than silently deleted.
4. Run `roadmap.mjs check`.

Done when: the item shows as `parked` or `dropped` in `status` and `check` reports no `parked-with-open-change` or `missing-ref` for it.

To resume a parked or dropped item, check whether its change was archived (an archived `<id>` or `YYYY-MM-DD-<id>` in `openspec list --all`). If it was, rename the item instead of setting `state` back: the kept `proposed_on` would let that archive mark it `done`, and `prune` would delete it. If the change was only deleted, set `state: ready` and re-run `propose`, which re-stamps `proposed_on`.

### Apply, archive, prune

- Implement with `openspec-apply-change` and finish with `openspec-archive-change`. Without that skill, first run `openspec instructions archive --change <id> --json` and handle any `lifecycleError` or `lifecycle` actions as for create; only then run `openspec archive <id>` (add `--yes` only with the user's agreement). The plain CLI archive runs no lifecycle actions.
- With `on_done: delete`, run `roadmap.mjs prune` after archiving; it deletes only non-milestone items derived `done`.
- Keep spec deltas, designs, and task lists in OpenSpec; item files hold only intent.

Done when: the change is archived and the item shows `done` (or its file is pruned).

### Upgrading an existing roadmap

Items finished before `proposed_on` existed have no stamp, so they are no longer `done`: `check` reports `archived-id-reuse` for each and `next` stops suggesting them.

1. Run `roadmap.mjs check` and list every `archived-id-reuse` finding to the user.
2. For each item the user confirms is the same, already-finished work, add the `proposed_on: <date>` line the message prints. Rename the rest.
3. Re-run `check`.

Done when: no `archived-id-reuse` finding remains, or the user has decided on each one.

## Gotchas

- `proposed`, `applying`, and `done` are derived; typing them is an `invalid-state` finding.
- `proposed_on` is written by `propose`. Do not hand-edit it: an archived change only marks a stamped item `done`. A value that is not a real `YYYY-MM-DD` date is ignored and reported as `invalid-proposed-on`.
- Reusing an archived change's id for new work is flagged as `archived-id-reuse`; rename the item. Add `proposed_on` by hand only if it really is the same, already-finished work.
- A skeleton is provisional. Keep imported items `idea` unless the user agreed their Why, Outcome, and Proof; guessed `needs` between ideas still influence `next`, which says so ("still unshaped ideas").
- A milestone is exactly an id listed in `config.milestones`; file shape does not make one. It needs non-empty `needs` and only `## Outcome` (`milestone-shape`).
- `inbox.md`, `README.md`, and files starting with `_` in the items folder are not items.
- Without a working `openspec` CLI the script falls back to scanning `openspec/changes/` and sees only repo-local changes, not changes in other planning homes; it prints a `Warning:` when that happens.
- Archived folders look like `openspec/changes/archive/YYYY-MM-DD-<id>/`; let `roadmap.mjs` match them instead of string-matching `openspec list` output.
