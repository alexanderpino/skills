# Plan forms

Every plan form becomes work items with: an id, plan documents (read-only context), a task list
(the completion record), and optionally acceptance criteria, a must-not list and dependencies.
An item is done when every task is ticked, every validator passes, no critic blocks and the final commands succeeded.

| `type` | Item per | Id | Task list | Prepare round when | Finalize |
|---|---|---|---|---|---|
| `openspec` | `openspec/changes/<name>/` (not `archive/`) | `openspec/<name>` | `tasks.md` in the change | `tasks.md` missing | `openspec archive <name> --yes` |
| `speckit` | `specs/<NNN-feature>/` with `spec.md` | `speckit/<dir>` | `tasks.md` in the feature | `tasks.md` missing (also writes `plan.md` if missing) | none |
| `stories` | story in a markdown or YAML file | `story/<ID>` | `<tracking_dir>/story-<id>/tasks.md` | always first time | none |
| `checklist` | `##` section with `- [ ]` lines (whole file if none) | `checklist/<slug>` | the file itself, section-scoped | never | none |
| `freeform` | the whole file | `plan/<slug>` | `<tracking_dir>/plan-<slug>/tasks.md` | always first time | none |
| `goal:` | the goal string | `plan/goal` | as freeform | always first time | none |

Options per source: `include` / `exclude` globs (openspec, speckit), `skip_complete` (default true,
false for openspec so complete-but-unarchived changes get verified and archived), `depends_on`
map (openspec, speckit), `sequential` (checklist, default true: each section depends on the previous).

## What the parsers read

- **OpenSpec**: `proposal.md`, `design.md`, `specs/**/*.md` as context; title from the proposal's
  first heading. Delta specs are protected: the builder never edits them; deviations go to
  the decisions file or `ask_person`. Archiving is done by the loop, not the builder.
- **Spec Kit**: `spec.md`, `plan.md`, `data-model.md`, `research.md`, `quickstart.md`,
  `contracts/**`. Unticked items in `checklists/*.md` are filed as inbox notes, not a stop -
  Spec Kit's own implement step would ask here; this loop does not wait.
- **Stories (markdown)**: a story starts at a heading containing an id (`US-12`, `PROJ-7`, `US3`)
  or "As a" / "Als". Inside it:
  - labels (heading or a line ending in `:`) matching *acceptance / acceptatiecriteria / AC /
    criteria / definition of done* collect bullets as acceptance criteria;
  - *must not / mag niet / out of scope / buiten scope / non-goal / verboden* collect constraints;
  - a line starting with Given/Gegeven/Scenario starts acceptance; Given/When/Then lines are kept;
  - `Depends on: US-1, US-2` / `Afhankelijk van:` sets dependencies.
- **Stories (YAML)**: `stories:` list (or a bare list) with `id, title, as_a, i_want, so_that`
  or `story`, `acceptance`, `must_not`, `out_of_scope`, `constraints`, `depends_on`.
- **Checklist**: level-2 headings that contain checkboxes; sections without checkboxes are skipped.
- **Freeform**: prose; the prepare round decomposes it into verifiable milestones.

Must-not items reach both builder and critics; a critic treats a violation as a high finding.

## Roadmap

- `roadmap.order`: refs placed first in this order; everything else follows in discovery order.
- `roadmap.depends_on`: `{ref: [refs]}`; merged with dependencies from the plans themselves.
- A ref is a full id (`openspec/add-auth`) or the bare name when unique (`add-auth`, `US-12`).
- Dependencies win over `order`. A cycle is an error at `check`.
- Items finished in earlier runs (an archived change) still satisfy dependencies.
- An item waits until what it depends on is done, and starts from that branch when it is not merged yet. With two
  separate unmerged branches it waits until the person merges them. Independent items go on meanwhile.
- `check` warns when several items have neither an order nor dependencies: they are then taken alphabetically.

## Task groups

The loop gives a builder one group per round, in a new session, and commits when its checks pass. A group is a `##`
heading in the task list; without headings the list is one group. Size a group so that one session can finish it: about
one thing that can be checked by itself. Builders may tick only the tasks they were given and may not reword any.

## Tasks for the loop or the person

A marker right after the checkbox and number takes a task away from the builder:

```markdown
- [ ] 3.1 [loop:compare] Compare the pictures with the reference
- [ ] 3.2 [person] Judge whether the water looks right in motion
```

- `[loop:<name>]` runs the command of that name from `task_commands`, when all groups are finished and before the
  review, so that critics see its output. It runs again after a fix. Text from a plan is never run as a command; an
  unknown name stops the item before any work.
- `[person]` becomes an inbox entry after the review, with the branch and the folder to look at. Other items go on. The item is not finalized
  or integrated until `close <item> 3.2`; `reject <item> 3.2 "<why>"` starts a fix round.
- Give each marked task its own number in the whole list; `check` and the approval refuse two with the same one.

## Finalizing

`frameworks.<name>.finalize` is one command or a list, run without a shell. Together they make one commit, may change only
`finalize_paths`, and are followed by the validators marked `at: finalize`. When one fails, nothing is committed.
A final command cannot write text that needs an agent, such as a summary in a changelog: make that a task in the last group.
