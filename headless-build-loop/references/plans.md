# Plan forms

Every plan form becomes work items with: an id, plan documents (read-only context), a task list
(the completion record), and optionally acceptance criteria, a must-not list and dependencies.
An item is complete when every task is ticked, every validator passes and no critic blocks.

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
  DECISIONS.md or `ask_person`. Archiving is done by the loop, not the builder.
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
- An item whose dependency did not finish is `blocked`; independent items still run.
