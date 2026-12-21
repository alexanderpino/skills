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
   skill it gets confused with. A user-invoked skill sets `disable-model-invocation: true`
   and still says in its description that it is user-invoked only, because not every agent
   honours that field (Codex reads `agents/openai.yaml` instead). The `name` is at most 64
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
5. **Bundle helpers, never a framework.** Add a script only for deterministic work, or for
   logic the agent would otherwise keep rewriting; otherwise prefer instructions. Each
   script is one self-contained file of at most 1,000 lines: standard library only or
   inline-pinned dependencies, no install step, no package or module tree. It runs
   non-interactively, has `--help` and clear exit codes, keeps its output short, and is
   tested by running it. `assets/` holds only short examples and templates the agent
   copies, at most 300 lines each. Point to every file from `SKILL.md` by its path
   relative to the skill folder and say whether to run it or read it; do not `@`-import it
   (a CLAUDE.md feature that would load the whole file on every run). Nothing the user's
   project imports at runtime ships in a skill: when a tool outgrows this rule, make it
   its own installable tool and have the skill call it.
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

## Proving a skill

9. **Evals and a fresh site.** `evals/` holds behaviour evals, at least three, written
   before the instructions and run against a no-skill baseline on each model the skill
   targets. A model-invoked skill also ships trigger evals with near-miss should-not
   cases; a user-invoked skill does not need them. After changing a skill, run
   `python3 tools/wiki.py` (`py -3` on Windows) and commit the regenerated `site/` pages,
   so that `python3 tools/wiki.py --check` passes.

`python3 tools/lint_skills.py` checks the mechanical half of these rules (frontmatter, name,
description length, sizes, links, routes to retired skills, packages, tests, evals) and
must pass before a push. The pre-push hook in `.githooks/` runs it; activate it once per
clone with `git config core.hooksPath .githooks`. Violations that existed when a rule was
added are frozen in `tools/lint_skills_baseline.json`: they may shrink, never grow. Add to
it only in a commit that says why.
