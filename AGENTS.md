# Skills Repository Rules

Rules for every skill in this repository, whichever agent or person writes it. They follow
Anthropic's skill authoring best practices, the Agent Skills specification (agentskills.io)
and OpenAI's Codex skills docs; where those disagree, the rule says which way this repo goes.

## What a skill contains

1. **Every section earns its place.** Each section changes what the agent does: a
   decision, a stop gate, a non-obvious failure mode, a route to a check, or a fact,
   template or example the agent would otherwise get wrong. Delete what the model already
   does by default. Keep the one-line reason behind each rule: a rule without its reason
   gets misapplied at the edges.
2. **The description routes; the name matches the folder.** Write the description in the
   third person (no "I" or "you"), at most 1,024 characters: what the skill does, then
   when to use it, key trigger first. Add "not for X (use Y)" only for a real neighbouring
   skill it gets confused with. A user-invoked skill sets `disable-model-invocation: true`,
   ships `agents/openai.yaml` with `policy.allow_implicit_invocation: false`, and still says
   in its description that it is user-invoked only: Claude Code reads the first, Codex the
   second, and other agents only the description. The `name` is at most 64
   lowercase letters, digits and single inner hyphens, equals the folder name, and
   contains neither `anthropic` nor `claude`.
3. **Steps are imperative; gated steps have an exit condition.** A phase that later work
   depends on, or that is easy to get wrong, ends with a checkable "done when". Leave
   judgment phases free rather than inventing gates for them.
4. **`SKILL.md` stays under 500 lines.** Put the rules that must never be missed near the
   top: after compaction an agent may keep only the start of a skill. Inline what every
   run needs, gotchas included. Move what only some runs need into `references/`, one
   level deep, each pointer saying when to load it. A skill without references is fine.
   Each fact has one owner; link to it instead of restating it.
5. **Bundle tools, never a framework.** A skill may ship a program that its steps run. It
   does not ship code that the user's project imports, links or deploys; that belongs in a
   library or tool of its own.
   - Add a program only for deterministic work, or for logic the agent would otherwise keep
     rewriting; otherwise prefer instructions.
   - A program has one entry point with `--help`, clear exit codes and short output, and
     runs non-interactively. It may be split into modules beside it in `scripts/`, each at
     most 1,000 lines.
   - It uses the standard library or inline-pinned dependencies, with no install step,
     package metadata, vendored `node_modules` or virtualenv.
   - A program of more than one file has automated tests, and every behaviour `SKILL.md`
     promises has one. `mission-control` was retired for promising steps its code lacked.
   - Code lives in `scripts/`. `assets/` holds only short examples and templates the agent
     copies, at most 300 lines each.
   - Point to every file from `SKILL.md` by its path relative to the skill folder and say
     whether to run it or read it; do not `@`-import it (a CLAUDE.md feature that would load
     the whole file on every run).
6. **Scripts check form; the model judges meaning.** Pattern matching is fine for form:
   frontmatter, headings, schemas, file layout. Whether a description is clear or a spec
   is complete stays with the model.
7. **Route to sibling skills by their live name.** When another skill in this repo owns a
   domain (`physically-based-rendering` for BRDF math, `gaia` for terrain and water),
   state only the integration seam and route the rest there. Name a skill that exists
   outside `obsolete/`, and say what to do when it is not installed.
8. **Name the current default where models drift to an outdated one.** State the current
   default and why, then name the legacy choice it replaces. Pin exact versions only in
   runnable commands; elsewhere name durable classes and have the skill probe for the
   rest, because pinned versions in prose go stale.
9. **Every instruction can be acted on and checked.** Write an action on a named thing,
   with its threshold or check: "split `SKILL.md` past 500 lines", not "keep it concise".
   Leave out placeholders for judgment ("best practice", "where appropriate", "as needed",
   "properly", "high quality", "etc.") and size words without a number ("large", "too
   many"); where the agent must judge, say what to weigh and what to report. Give one name
   to each thing and keep it. Give the reason instead of capitals (MUST, NEVER, CRITICAL):
   shouting makes a model over-apply a rule at its edges. Pair each ban with what to do
   instead.

## Proving and publishing a skill

10. **Evals and a fresh site.** `evals/` holds behaviour evals, at least three, written
    before the instructions and run against a no-skill baseline on each model the skill
    targets. A model-invoked skill also ships trigger evals with near-miss should-not
    cases; a user-invoked skill does not need them. After changing a skill, run
    `python3 tools/wiki.py` (`py -3` on Windows) and commit the regenerated `site/` pages,
    so that `python3 tools/wiki.py --check` passes.
11. **`README.md` lists every skill.** When a skill is added, renamed or retired, update
    its three entries in the root `README.md` in the same commit: the table row
    ``| [`name`](name/) | ... |``, the install line
    `npx skills add github:alexanderpino/skills/<name>`, and the `├── name/` entry in the
    layout tree. A retired skill loses all three. The README is how people find and
    install a skill; a missing line means it cannot be installed by copy and paste.

`python3 tools/lint_skills.py` checks the mechanical half of these rules (frontmatter, name,
description length, the user-invoked guard, sizes, links, routes to retired skills,
packages, vendored code, code outside `scripts/`, `--help`, tests, a list of vague phrases
and all-caps commands, evals, README entries) and must pass before a push. Rule 9 is only
half mechanical: the phrase list catches the common cases, and a reviewer judges the rest.
The pre-push hook in `.githooks/` runs the linter; activate it once per clone with
`git config core.hooksPath .githooks`. Violations that existed when a rule was
added are frozen in `tools/lint_skills_baseline.json`: they may shrink, never grow. Add to
it only in a commit that says why.
