# Placing Items and the Daily Order Check

Read this when you place a new item, run the daily check, or judge its proposals. The orchestrator does not need it: "Check the order" in `SKILL.md` holds its part. The first check of a roadmap, and any check of more than what changed, is in `ordering-in-depth.md`, with the scheduling standards (PMBOK, GAO) that these rules come from. Read that file only for such a check.

`next` computes its ranking from `needs`, so the order is as good as the `needs`. `roadmap.mjs check` proves that every need points at an existing item; it cannot tell whether the need is real. One need added for convenience can hold back hundreds of items through the chain behind it. Judging each need once, when it is added, prevents that; judging it again every day only costs tokens.

Run the commands from the repository root, as `node <skill-dir>/scripts/order.mjs` and `node <skill-dir>/scripts/roadmap.mjs`; the text below shortens them to the file name.

## Contents

- What counts as a need
- Placing a new item
- The daily check
- The critic
- Applying
- The record: `roadmap/_order.md`
- The report

## What counts as a need

Item A needs B in two cases:

- **Mandatory.** A's `## Outcome` or `## Proof` cannot be reached without something B delivers, because A's implementation calls it, reads it or extends it. Name that thing, with `path:line` where the code exists.
- **Rework.** A can be built first, but would have to be rebuilt once B exists. Name what would be rebuilt, and keep the reason in A's `## Why`. When neither item mentions rework, only adding to A later does not count as rework.

**A written reason stands.** When A or B says that A comes after B because something would be built twice, that is a decision of whoever wrote it, who knew more than the text shows. Keep the need, also when the code or your own judgment says that little would be rebuilt; in that case list it for the user. A written reason of convenience ("quicker", "easier") does not make a need. Neither does a line marked "order check" stand by itself: an earlier scan wrote it, so judge it like any other need when its item changes or in a full check.

Other reasons do not make a need:

| Reason given | Record instead |
| --- | --- |
| Convenience: with B, A is easier to set up, show or test | Nothing in `needs`; the record keeps that it was removed |
| Same area: both change the same thing | `touches` in both items |
| Preference: the user wants B first | A pin with its reason, if the user said so |
| Habit: the list was copied from a sibling, or a bulk rename put it there | Nothing: there is no reason to keep |
| Outside the roadmap (PMBOK: external), such as a delivery by another team | `## Open questions` of A |

If only a part of A needs B, propose splitting A instead of holding all of it back.

**Before a need goes, look behind it.** A may reach other open items only through B. Removing "A needs B" drops those too. If A needs one of them, by the same two cases, the proposal is "A needs that one instead of B", accepted or rejected as a whole.

## Placing a new item

Capture in the inbox stays free of this. Before an item counts as shaped, answer both directions:

1. **What does it need?** Apply the test above to each candidate.
2. **What needs it?** Search the open items for what this one delivers. Add it to the `needs` of each `idea` item that passes the test. This is the direction that gets forgotten: without it a new foundation ranks last, because nothing waits for it.
3. **Does a milestone need it?** Only if that milestone's outcome cannot be reached without it.
4. Run `order.mjs`, except in the daily check. If the item is listed under "No open needs, nothing waits for it, no milestone", that must be a conclusion from steps 1 to 3, not an omission: write the reason in its `## Why`.

Search with `grep` over `id`, `title` and `## Outcome`, and open only the items that match. Return the ids you linked, each with its reason. Name separately, without changing them, a `ready` item that passes the test (the next order check judges it with its critic) and a milestone from step 3 (the user decides, because it changes the milestone's scope).

## The daily check

It judges only what changed since the last check. Do not read other items, chokepoints or the whole of `_order.md`.

1. Run `order.mjs --due --top 15`. It lists the items that were added or got other needs, without a verdict in `_order.md`, those with the most items waiting first. Judge the ones shown; the rest stays due for a next run.
2. For a new item, do "Placing a new item". For a changed one, apply "What counts as a need" to the needs after `+` and `-` only. Open that item and the items it names, and code only when their text does not settle it. If the text does not settle it either, leave the need as it is and record it as unsettled.
3. Sort the changes:
   - **No critic:** adding a need to an item for which fewer than 5 others wait. It holds back little and is easy to undo. Apply it.
   - **Critic:** removing or replacing a need, adding one to an item for which 5 or more wait, and a new foundation item.
4. Only if there are changes for the critic, write them to a proposals file outside the repository: the change (`needs <id> --add|--remove <dep>`, or a new `idea` item with its needs), the case it rests on (mandatory, rework, or none), what lies behind a need that goes, and the evidence (`path:line`, or the sentence of the item).
5. Continue with the critic if there is something for it, then applying, the record and the report.

Done when: every item shown in step 1 has a verdict in the record or waits for a critic that could not be started.

## The critic

One agent that did not write the proposals judges all of them, because the agent that found a pattern tends to see it everywhere. Start one, not one per proposal: starting an agent costs more than judging a few proposals. Use a mid-tier model, or the strongest one available (Opus when running Claude) if the file holds a foundation proposal: a new item, or adding or removing a need on an item that delivers something several others build on (a format, a registry, an interface, a stage of a pipeline). Whether later work would have to be rebuilt is a design judgment, and in trials the tiers disagreed exactly there.

If you cannot start an agent, or cannot choose its model, return only the path of the proposals file and whether it holds a foundation proposal, and stop: the orchestrator starts the critic and then lets you continue at "Applying".

The critic gets the proposals file, this file and read access to the repository. It reads "What counts as a need", this section and the files each proposal names, and tries to refute each one:

- **Removing a need:** look for the thing in the needed item that the outcome, proof or code does use; for a part of A that would be rebuilt once B exists, also when the outcome can be reached without B; for a sentence in A or B that says so, which settles it; and for an open item that A needs and reaches only through B. Found: reject.
- **Adding a need:** look for a way to reach the outcome without it and without rework. Found: reject.
- **A new item:** look for an open item, spec or archived change that already delivers it. Found: reject, and name that item, so that the need on it can be proposed instead.

It writes `agree` or `reject` with one line of evidence under each proposal and changes nothing in the repository. A rejected proposal is not argued again but recorded; a replacement the critic named counts as agreed.

## Applying

Apply, without asking, what the critic agreed to and what needed no critic:

- `roadmap.mjs needs <id> --add <dep>,<dep> --remove <dep>`, with all changes to one item in one command (ids separated by commas; of a repeated option only the last counts), which is refused or written as a whole. For a proposal over two items, remove before you add, because reversing a need the other way round is refused as a cycle; if one half is refused, undo the other. Record a refused proposal as unsettled, with the message;
- for a rework need, one line with the reason in A's `## Why`, ending in "(order check, <date>)", unless a reason stands there already. A discretionary dependency that is not documented looks like convenience to the next scan. This is the only text of an existing item that the scan changes;
- a missing foundation as a new item in state `idea`, placed in both directions.

Leave these to the user, listed in the report with a recommendation:

- pins, the order of `config.milestones`, and the `needs` of a milestone, because they hold the user's priorities and scope. The test above does not fit a milestone, which has no implementation;
- dropping, merging, splitting or rewriting an existing item, and promoting one to `ready`;
- the needs of an item that is `proposed` or `applying`, because its work is under way;
- two items whose outcomes contradict each other;
- a written rework reason that you believe is wrong;
- an Outcome that still says the item makes what a new foundation item now delivers, with the sentence that should replace it. Left as it is, `propose` copies it into the change and the thing is built twice after all.

Run `roadmap.mjs check` after the last change. If it has a finding that is not there before, undo the change that caused it and record it as rejected: the opposite `needs` command, and for a new item first take it out of the `needs` of others, then delete the file you created. If the repository keeps the dependency graph in a file (`<!-- roadmap-diagram:begin -->`), refresh it with `roadmap.mjs status --format mermaid --write <file>`. Commit only if the user or the repository's instructions allow it; otherwise leave the changes in the working tree and say so.

If nobody can start a critic, leave the proposals that need one unapplied and out of `_order.md`, so that the next check still sees them. Report how many wait in the file, with its path.

## The record: `roadmap/_order.md`

It marks when the last check ran and holds the verdicts, so that nothing is judged twice. `order.mjs --due` reads it, so keep the form of the lines. Files starting with `_` are not items.

```markdown
# Order check

Last check: 2026-01-31, at commit 0123456789ab

## Judged

- add-swim needs add-water: added, its proof floats a body (2026-01-30)
- add-swim needs add-handle: removed, convenience (2026-01-30)
- add-climb needs add-jump: real, `src/move/climb.ts:40` calls the jump arc (2026-01-30)
- add-dive needs add-swim: unsettled, its text does not say (2026-01-30)
- add-climb needs add-water: rejected, no text or code of it touches water (2026-01-31)

## Nothing missing

add-run, add-ground (2026-01-31)
```

- One line per pair of items, always `- <id> needs <id>: <verdict>, <reason> (<date>)`. The verdict is `added`, `removed`, `real`, `unsettled` or `rejected` (a need that was proposed and not added). A removal that the critic rejected is `real`. Replace the line when the pair is judged again.
- "Nothing missing" lists new items for which no need was missing in either direction. A new item must stand there or be the first id of a line under "Judged", or it stays due.
- Find the lines to change with `grep`; do not read the file as a whole.
- Set "Last check" to today and the `HEAD` you ran on once `order.mjs --due` says that nothing is left. While items are left, change only the date.

## The report

Return only this to the orchestrator, at most 18 lines, with no file contents, graph or list of everything you read:

1. The next 5 to 10 items in order, one line each: id, then in a few words why it stands there. Take them from "Next" in `order.mjs --due`, run again after applying. Mark an `idea` with "shape first".
2. One line: which needs changed and what that frees or holds, or "the order was right"; and the id of each new item, with its reason.
3. One line, only what applies: a new finding of `check`, items that are still due, a `Warning:` that stayed after a second run, and whether the changes are committed or in the working tree.
4. Only if there are any: up to five decisions left to the user, one line each with the recommendation, and how many more there are.
