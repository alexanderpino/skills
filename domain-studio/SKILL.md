---
name: domain-studio
description: >-
  User-invoked only: runs when the user types /domain-studio (Claude Code) or
  $domain-studio (Codex); do not load it because a request mentions agents,
  roles, rules, hooks, settings or AGENTS.md. Builds a studio for any domain:
  a repository staffed like a professional company in that field, every
  function a researched, sourced agent role, with path-scoped rules, lifecycle
  workflows and gates, knowledge packs, reference documents, helper scripts,
  hooks and settings for Claude Code, plus an AGENTS.md index other agents
  read. One spec, .studio/studio.toml, holds the structure; a bundled script
  generates the files from it, leaves hand-written text alone and lints the
  files against it. Use to set up a studio in a new or existing repository,
  to add a department, role, variant or workflow to one, or to check one
  against its spec.
disable-model-invocation: true
---

# Domain studio

A **studio** is a repository staffed like a professional company in its field:
every role a real job, every place owned by one role, every piece of work moving
through workflows and gates. This skill builds one for any domain. It carries no
domain knowledge: the roles and what they know come from research into the
profession, the rest from the user and the repository.

One file holds the structure: the **spec**, `.studio/studio.toml`. Change the
structure there and regenerate; a role, rule or table written by hand into
`.claude/` drifts from the spec, and `lint` reports it. The script owns
frontmatter and the text between `studio:begin` and `studio:end` markers; an
author owns every other line, and the script leaves those alone.

Names: a role is an `[[agent]]` row, a workflow a `[[skill]]` row, a setting a
`[[knob]]` row. Use the row names when you talk to the user about the spec.

## Running the script

Run `scripts/studio.py` from this skill's folder, never from a copy in the
project: `python3 <skill>/scripts/studio.py <command> --root <project>`, where
`<skill>` is the folder this file is in (on Windows `py -3` in place of
`python3`). It needs Python 3.11 or later and nothing else. The commands below
write `studio.py` for that whole line. Commands and their exit codes:
[references/spec.md](references/spec.md#commands).

## Which run this is

| The repository has | Run | Start at |
|---|---|---|
| No `.studio/studio.toml`, little or no code | **new** | step 1 |
| No spec, existing code or documents | **adopt** | step 1; places and variants are read from the repository, never invented |
| A spec, and the user wants more roles, a variant, a phase | **extend** | step 2 for new roles, else step 3; touch only the new rows |
| A spec, and the user wants it checked | **check** | step 7; report, and change nothing until the user picks the fixes |

## Steps

1. **Frame the domain.** Run `studio.py init`, then fill `[studio]` by interview: [references/intake.md](references/intake.md). A request as broad as "software" or "games" does not fix the roster: a five-person agency and a three-hundred-person company staff differently. Ask the frame questions in one message, each with your proposed answer, and stop there: build no spec rows until the user answers. "Don't ask me questions" does not waive this; it makes the proposed answers the quick way to reply.
   Done when the user has confirmed, in their own words or by approving yours, what the project makes, which organisation it is staffed like, how work is approved, and which variants it must support.

2. **Research the profession.** Search online, and save what you find. First the company: every function a professional organisation of this kind has, product and support alike, each becoming a role: [references/roles.md](references/roles.md). Then what those roles know: the recurring cases, standards, practices and templates of the field: [references/research.md](references/research.md).
   Done when every department has a saved source, the user has seen the role inventory (job title, department, reporting line, responsibilities, source), and the user has chosen which cases the knowledge packs cover.

3. **Decompose the domain into the spec.** Phases and gates, artefacts, places, the roster, rules, workflows, packs, documents, scripts, settings, hooks: [references/decomposition.md](references/decomposition.md). Keys: [references/spec.md](references/spec.md); a filled-in spec with every table: `assets/examples/firmware.studio.toml` (read it).
   Done when `studio.py validate` passes and every line `studio.py coverage` prints is either fixed or accepted by the user by name.

4. **Get the spec approved.** Show `studio.py plan`, the roster by tier, the `[[skill]]` rows by phase, the unsourced roles, and the number of files that need a body. Writing those bodies is the expensive part; say so with the count.
   Done when the user approves the spec, or cuts it and step 3 is green again.

5. **Scaffold.** Run `studio.py scaffold`. Report every line that begins `left`, with its path: each is a file the user owns that the script did not change. `left CLAUDE.md` means Claude Code will not load the studio's index until the user adds a line `@AGENTS.md`; the other `left` files merge by hand, with the user's approval.
   Done when a second `scaffold` reports `created 0, updated 0`.

6. **Write the bodies, in waves.** One department or one phase per wave, each file to the anatomy for its kind: [references/authoring.md](references/authoring.md).
   Done when `studio.py status` shows every kind fully written and `studio.py lint` passes.

7. **Verify and hand over.** Run `studio.py lint` and `studio.py coverage`, and the load test in [references/authoring.md](references/authoring.md#load-test) if a fresh session is available. `lint` findings are defects; `coverage` lines are observations to weigh, so report them apart.
   Done when the user has a report with: the counts from `plan`, the `lint` result, every role, pack, rule, document and assumption that rests on `model` by name, each check that was not run and why, and the pointer to `.claude/docs/extending.md`.

## Files in this skill

- `scripts/studio.py`: run it, as above. Its tests: `python3 -m unittest discover -s scripts/tests`, run from this folder after changing the script or anything in `assets/kernel/`.
- `assets/kernel/`: the templates `scaffold` fills (stubs, hooks, kernel documents, the spec skeleton, the settings skeleton). The script reads them; edit them only to change what every studio gets.
- `assets/examples/firmware.studio.toml`: read it as a model spec.

## What each agent tool loads

Claude Code loads agents, path-scoped rules, skills and hooks from `.claude/`.
Other agents read `AGENTS.md` and follow its pointers into the same files. What
each tool loads, and its limits: [references/cross-agent.md](references/cross-agent.md).
Read it before changing where a file lives or how the index imports it.
