# OpenSpec mode

Read this when the project uses OpenSpec. It covers what spec-writer needs to
draft a delta that `openspec validate --strict` accepts and `openspec archive`
can apply. The notes were checked against the version `openspec --version`
printed as 2.3.0; on another version, run the commands below and let the live
instruction and `validate --strict` win where they disagree with this file.

## Contents

- Read the live rules first
- Choose the delta operation
- Format
- What stays out of the delta
- Checks

## Read the live rules first

The installed OpenSpec version is the source of truth, and this page only
summarises it. Before drafting, run:

```
openspec list --json
openspec instructions specs --change <change-id> --json
```

- `openspec list --json` lists the active changes. Archived changes under
  `openspec/changes/archive/` are history, so do not audit them as active
  work.
- The `instruction` field of the second command holds the current format
  and validation rules. Where those differ from this page, follow them. Its
  workflow directions (when to write files, how to announce them) are for
  agents that create changes; spec-writer's own rule holds: write only when
  the user asks.
- The same response may carry the project's own `context` (text) and
  `rules` (a list, already filtered to specs), present only when
  `openspec/config.yaml` sets them. Read both: `context` may set the artifact
  language (write requirement text in it), and `rules` adds house rules.
- `planningHome.root` is where the main specs live:
  `<planningHome.root>/openspec/specs/<capability>/spec.md`. It can lie
  outside the repository when the project plans in a store.

A change folder holds `proposal.md`, an optional `design.md`, `tasks.md`,
`.openspec.yaml` and `specs/<capability>/spec.md`, the delta that
spec-writer drafts.

**No change yet.** When `openspec list --json` shows no change this work
belongs to, `openspec instructions` has nothing to read and fails. Ask the
user which change the spec is for. If there is none, draft the delta in the
chat using this page, and say that the change itself (proposal, tasks) is
created with `openspec-propose`, which can take the delta as its spec.
Without a change there is no `planningHome`: the main specs are under the
`root.path` that `openspec list --json` returns, at
`<root.path>/openspec/specs/`, and `openspec list --specs --json` lists them.
Read the project's `context` and `rules.specs` straight from
`<root.path>/openspec/config.yaml`, since there is no instructions response
to carry them.

## Choose the delta operation

Choose the operation by where the requirement exists today, not by whether
its text changes; archive refuses a delta that uses the wrong one. Row 1 is
not in the live instruction; the format notes in the rest serve when no change
exists yet.

| Situation | Operation |
|---|---|
| The requirement exists only in this change's delta and has not been archived | Edit its block in place, in the section where it already sits (usually `## ADDED Requirements`). MODIFIED would be refused at archive, because the main spec has no such requirement. |
| The requirement is in the main spec and its behavior changes | `## MODIFIED Requirements`: copy the whole block from the main spec, keep the `### Requirement:` header text exactly as it is, and keep every existing scenario by name (edit them and add new ones). Archive aborts on an unknown header, and validate errors on a dropped scenario. |
| The requirement is in the main spec and only its name changes | `## RENAMED Requirements` with ``- FROM: `### Requirement: <old>` `` and ``- TO: `### Requirement: <new>` ``. If the behavior changes as well, add a MODIFIED block under the new name. |
| The requirement is in the main spec and is withdrawn | `## REMOVED Requirements` with the header, a `**Reason**:` line and a `**Migration**:` line. |
| New behavior in an existing capability | `## ADDED Requirements`. |
| A capability with no main spec yet | `## ADDED Requirements` only, preceded by `## Purpose`: one or two sentences, at least 50 characters, which is the spec's one-sentence goal. Without it, archive leaves a `TBD` placeholder in the new main spec. |

A kept MODIFIED scenario whose name states the old value ("Link used within
30 minutes" when the limit becomes 15) keeps its name, because a renamed
scenario counts as dropped and validate errors. Fix its steps, add a scenario
under an accurate name, and tell the user the old name now misleads. If they
want the names right, the way out is REMOVED plus ADDED under a new
requirement name.

## Format

The `instruction` field gives the format (`### Requirement:`, `#### Scenario:`
with exactly four `#`, steps as `- **WHEN** ...` bullets). What it does not
say:

- Requirement text in the project's language still carries the English
  `SHALL` or `MUST` ("Das System SHALL …"); validate looks for those exact
  words and warns otherwise, which fails `--strict`.
- Steps inside a fenced code block are not read, so the scenario counts as
  having no steps: a warning that fails `--strict`. Gherkin-case
  `Given`/`When`/`Then` lines without bold fail `--strict` the same way.
- The 500-character limit on a requirement's description has one case the
  done condition must allow: a MODIFIED requirement whose description in the
  main spec is already longer keeps its text whole, as the instruction says,
  so `--strict` warns. Tell the user; splitting it is a change of its own.
- OpenSpec has no `Scenario Outline`. Write one scenario per boundary row.

## What stays out of the delta

A requirements section holds `### Requirement:` blocks and nothing else.
Out of Scope, Open Questions, Glossary and Implementation constraints stay
out of the delta in every form, heading or bold label. As a `###` heading
inside a requirements section, archive aborts; as a bold label after a
scenario, archive copies the text into the main spec; as a top-level section,
`--strict` fails and archive drops it. Give them in the chat instead, saying
where each belongs:

- Out of Scope: the change's `design.md` under *Goals / Non-Goals*, or
  `proposal.md` under *What Changes*.
- Glossary and Implementation constraints: `design.md`.
- Open Questions: the conversation, until they are decided.

## Checks

Before showing a delta, confirm all of these. The length part of 4, the
bold-step part of 5, check 6 and leftover `[proposed]` markers are
mechanical:
`python3 <skill folder>/scripts/check_spec.py delta <spec.md>` (`py -3` on
Windows) lists each problem and exits 0 when there is none.

1. Each requirement sits under the operation the table gives for where it
   exists today.
2. Every MODIFIED header matches the main spec exactly, and every scenario
   name the main spec has for that requirement is still present.
3. Every RENAMED entry uses FROM/TO, and every REMOVED entry has Reason and
   Migration.
4. A new capability starts with `## Purpose` of at least 50 characters.
   Validating the change does not check its length; the main spec fails
   `--strict` after archive if it is shorter.
5. Every scenario has a GIVEN or WHEN step and a THEN step, written as bold
   bullets outside any code fence.
6. Each requirements section holds only `### Requirement:` blocks; the
   words Out of Scope, Open Questions, Glossary and Implementation
   constraints appear nowhere in the delta, as a heading or as a label.

**Done condition.** When the delta is written into the change, run
`openspec validate <change-id> --strict --json`. It is done when the change
shows `"valid": true` and an empty `issues` list. A valid change can still
carry INFO issues, such as "Archive would refuse this delta" or a header that
is "ignored by validation", and archive then fails; so any issue at any level
means not done. Validate does not see `[proposed]` markers, and archive copies
them into the main spec as text, so a delta that still holds one is a draft
(SKILL.md, *The user decides*). The only issue allowed is the long-description warning for an
existing MODIFIED requirement (see Format), and only after telling the user.
