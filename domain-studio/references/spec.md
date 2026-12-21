# The spec: `.studio/studio.toml`

TOML. A filled-in example with every table: [`assets/examples/firmware.studio.toml`](../assets/examples/firmware.studio.toml).
Names and ids are kebab-case and unique within their table.

## `[studio]`

| Key | Meaning |
|---|---|
| `name`, `domain` | The studio's name, and one sentence on what it makes and for whom. Both appear at the top of `AGENTS.md` |
| `collaboration` | `ask-first` or `scoped`: the working agreement written into `AGENTS.md` |
| `not_assessed` | The verdict for "could not look". Every gate and every review or gate skill must list it |
| `index_budget_kb` | Limit for what every session loads: `AGENTS.md`, `CLAUDE.md`, its imports, rules without paths. `lint` fails above it |
| `listing_budget_kb` | Limit for all agent descriptions plus the descriptions of model-invoked skills. `lint` warns above it |
| `checkpoint`, `config` | Paths of the work-in-progress file and the project settings file |

## `[models]`

`ladder` lists the tiers from lowest to highest; that order is the escalation
order. Each `[models.tier.<name>]` has `model` and optionally `effort`. An agent
names its tier in `model_tier`.

## `[variants]`

One axis on which projects differ. `axis` is the settings key that selects a
row; `columns` are the facts each row gives; each `[[variants.row]]` has `name`
and every column. A column name in braces, `{code_root}`, in an area, artefact
or rule path stands for that column: generated paths list every row's value.

## Tables

| Table | Keys | Notes |
|---|---|---|
| `[[knob]]` | `key`, `values`, `default`, `writer`, `effect` | A setting. `writer` is the skill that sets it. Read by skills through `reads` |
| `[[phase]]` | `id`, `name`, `exit_gate` | In lifecycle order. The first is the starting `stage` in the settings file |
| `[[agent]]` | `name`, `title`, `basis`, `tier`, `department`, `reports_to`, `decides`, `model_tier`, `tools`, `description`, `when`, `max_turns` | A role. `title` is the job title as the profession writes it; `basis` is where the role comes from ([roles.md](roles.md)). Tier 1 has no `reports_to` and must have `decides`. Others report to a role in a higher tier |
| `[[area]]` | `path`, `holds`, `owner` | A folder and the one role that owns it |
| `[[artefact]]` | `id`, `name`, `path`, `phase`, `owner`, `sections`, `basis` | `sections` are the required headings; with them a template is generated and `basis` is required |
| `[[omitted]]` | `title`, `reason` | A function the company has and the user chose to leave out. Listed in the roster |
| `[[rule]]` | `name`, `paths`, `owner`, `summary`, `basis`, `when` | `paths` are globs; a rule must have at least one |
| `[[pack]]` | `set`, `name`, `summary`, `owner`, `basis` | Knowledge about one recurring case; packs of one kind share a `set` ([research.md](research.md)) |
| `[[doc]]` | `name`, `topic`, `owner`, `basis` | A reference document on a practice that spans roles |
| `[[script]]` | `name`, `language`, `purpose`, `used_by` | A helper a workflow runs; `language` is `sh` or `py`; `used_by` lists skills. A test file comes with it |
| `[[gate]]` | `id`, `owner`, `decides`, `verdicts` | `decides` is the question it answers |
| `[[skill]]` | `name`, `kind`, `phase`, `agents`, `gates`, `consumes`, `produces`, `reads`, `packs`, `verdicts`, `invocation`, `description`, `argument_hint`, `allowed_tools`, `model` | A workflow. `kind`: `setup`, `authoring`, `review`, `gate`, `pipeline`, `planning`, `utility`. `phase = ""` means any phase. `review` and `gate` need `verdicts`. `invocation`: `user` (default; typed by name, costs no context) or `model` |
| `[[protect]]` | `paths`, `message` | The write guard, `.claude/hooks/guard-write.sh`, blocks these paths and shows the message. It blocks Write and Edit calls on them, and Bash commands that name one as the target of `>` or `>>`, of `tee`, as the destination of `cp`, `mv` or `install`, or as a file of `sed -i`. It is a pattern check: a path built at run time (a variable, a script, `python -c`), a quoted path with spaces, and deletions are not blocked |
| `[[hook]]` | `name`, `event`, `matcher`, `purpose` | A hook to write by hand; registered in `settings.json` |
| `[[assumption]]` | `claim`, `basis` | A fact the studio rests on. `basis = "model"` is listed at hand-over |

`basis` is `user`, `repo`, `source:<url or path>` or `model`. It is required on
agents, rules, packs, documents and artefacts with sections; `coverage` lists
every `model`.

`when` is `key=value` or `key=a|b`, where the key is the variant axis or a knob.
An agent or rule with `when` tells its reader to step aside otherwise.

## What is generated

| From | File | The script owns |
|---|---|---|
| `[[agent]]` | `.claude/agents/<name>.md` | frontmatter, `scope` block |
| `[[rule]]` | `.claude/rules/<name>.md` | frontmatter (`paths`), `scope` block |
| `[[skill]]` | `.claude/skills/<name>/SKILL.md` | frontmatter, `contract` block |
| `[[gate]]` | `.claude/docs/gates/<id>.md` | `contract` block |
| `[[artefact]]` with sections | `.claude/docs/templates/<id>.md` | nothing after creation |
| `[[pack]]` | `.claude/packs/<set>/<name>.md` | `scope` block |
| `[[doc]]` | `.claude/docs/<name>.md` | `scope` block |
| `[[script]]` | `.claude/scripts/<name>.<ext>`, `.claude/scripts/tests/test_<name>.<ext>` | nothing after creation |
| all tables | `.claude/docs/roster.md`, `coordination.md`, `rules-by-path.md`, `workflows.md`, `artefacts.md`, `library.md`, `config.md`, `escalation.md` | one block each |
| kernel | `.claude/docs/checks.md`, `checkpoint.md`, `extending.md`; `.claude/hooks/session-start.sh`, `guard-write.sh`, `log-agent.sh` | the whole file |
| `[[hook]]` | `.claude/hooks/<name>.sh` | nothing after creation |
| all | `.claude/settings.json`, `.claude/studio/protected.tsv` | the whole file |
| `[studio]` and tables | `AGENTS.md` | the `collaboration`, `layout`, `decides` and `workflows` blocks |
| | `CLAUDE.md`, the settings file | created when absent, then never touched |

A whole file the script owns is replaced on `scaffold` unless it was changed by
hand; then it is reported as `left` and stays.

## Commands

| Command | Does | Fails when |
|---|---|---|
| `init` | Writes the spec skeleton. Nothing else is copied into the project: the script runs from the skill folder | never overwrites a spec |
| `validate` | Checks the spec against itself | a reference does not resolve, a verdict list lacks the could-not-look value, a table that must have rows is empty |
| `coverage` | Lists what is unowned, unreviewed, unused or unsourced | the spec does not validate. Its lines are observations |
| `plan` | Counts the files, and how many need a body; `--files` lists them | |
| `scaffold` | Creates and updates files; `--force` also replaces hand-changed generated files | the spec does not validate |
| `status` | Written and stub counts per kind; `--files` lists the stubs | |
| `lint` | Checks the files against the spec; `--allow-stubs` skips files still holding a stub | see below |

`lint` findings: `missing` (planned, not on disk), `drift` (frontmatter or a
block differs from the spec), `stub`, `mention` (a skill or gate never says when
it uses an agent, gate, setting, verdict, pack set or script the spec gives it), `orphan` (a file
with no row), `hook-unregistered`, `index-import` (`CLAUDE.md` does not import
`AGENTS.md`), `index-budget`, `listing-budget`, `unsourced`.
