# Workflows

Each workflow is a skill: `.claude/skills/<name>/SKILL.md`. Generated from `.studio/studio.toml`.

<!-- studio:begin workflows -->
## Design

| Workflow | Kind | Agents | Gates | Reads | Writes |
|---|---|---|---|---|---|
| `design-doc` | authoring | `technical-director` | - | - | `design-doc` |
| `design-review` | review | `web-lead` | `design-gate` | `design-doc` | - |

Exit gate: `design-gate`

## Build

_None._

## Any phase

_None._
<!-- studio:end workflows -->
