# {{name}}

{{domain}}

This repository is run as a studio: specialised roles, each owning part of the
work, following shared workflows. `.studio/studio.toml` defines the roles, the
places they own and the workflows; the tables below are generated from it.

## How we work

{{collaboration}}

## Where things live

{{layout}}

Change a file only in a place your role owns. For any other place, hand the
work to its owner or ask the user.

## Who decides

{{decides}}

Two roles that disagree take it to the lead they share. The rules are in
`.claude/docs/coordination.md`; every role and what it owns is in
`.claude/docs/roster.md`.

## Standards

Before changing a file, apply the rule whose paths match it:
`.claude/docs/rules-by-path.md`. Claude Code loads the matching rule itself.

## Domain knowledge

Knowledge packs, reference documents and helper scripts are listed in
`.claude/docs/library.md`. Read a pack or document when a workflow names it.

## Workflows

{{workflows}}

Each is a skill, `.claude/skills/<name>/SKILL.md`. What each reads and writes is
in `.claude/docs/workflows.md`; what each artefact is and who reviews it is in
`.claude/docs/artefacts.md`.

## Settings

`{{config}}` holds the project's settings. Read a key from it when a workflow
names one; keys, values and effects are in `.claude/docs/config.md`.

## Checkpoint

`{{checkpoint}}` is the memory of the work in progress. Read it first after a
restart or a compaction, and update it when a decision is made or a step ends:
`.claude/docs/checkpoint.md`.
