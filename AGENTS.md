# Skills Repository Rules

Authoring and review rules for every skill in this repository (grounded in `writing-for-agents`, `skill-development`, and `tools/wiki.py`).

## A Skill Must Be a Skill (Not an Encyclopedia or Framework)

- **Shape behavior, do not lecture.** Every section in `SKILL.md` and `references/` must change a decision, enforce a stop gate, catch a non-obvious failure mode, or route to a check. Delete textbook explanations and generic no-ops the model already obeys by default.
- **Keep triggers razor-sharp.** Write frontmatter `description` in third-person with front-loaded trigger branches and explicit negative exclusions — or set `disable-model-invocation: true` for human-invoked-only skills so they pay zero permanent context load.
- **Imperative voice and checkable completion criteria.** Write `SKILL.md` in imperative form (no pep talk, no vague "be thorough") and give every workflow phase concrete, verifiable exit conditions.
- **Progressive disclosure, zero duplication.** Keep `SKILL.md` a lean router (shorter than `references/` — `tools/wiki.py` flags heavier routers) with branch-loaded pointers so agents only load references matching the active task. Keep one owner per fact/schema.
- **No bundled application code or uncompiled code dumps.** Do not ship starter repos, runtime skeletons, bespoke cookers/linters, git wrappers, or long inline source listings in Markdown. Keep `assets/` to minimal schemas/templates.
- **Scripts validate or probe; the model thinks.** Use `scripts/` strictly for deterministic checks LLMs are unreliable at (schema/DAG validation, invariant guards, host probes, state tracking), backed by unit tests. Never replace agent judgment with regex or keyword heuristics.
- **Delegate sibling domains.** When another skill in this repo owns deep domain theory (e.g., `physically-based-rendering` for BRDF math, `gaia` for terrain/water algorithms), specify only the integration seam and route the rest there.
- **Counter training-data gravity without hardcoding volatile versions.** Explicitly reject outdated legacy defaults that models reflexively pull from older training data (requiring an explicit ADR/justification to use them), while anchoring modern choices to durable architectural classes and build-time probing instead of hardcoded patch versions or API trivia that rot.
- **Prove every skill with evals and `wiki.py`.** Ship behavioral + trigger-boundary `evals/` and pass `python tools/wiki.py --check` after updating `site/`.
