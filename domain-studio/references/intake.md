# Framing the domain

The frame is four answers. Everything later is derived from them, so get them
from the user, not from a guess. Ask them together, each with the options you
would pick and why.

| Question | Why it changes the studio | Lands in |
|---|---|---|
| What does the project make, and for whom? | Names the domain and its vocabulary | `[studio] name`, `domain` |
| Which organisation is it staffed like: what kind of company, how big, at what quality bar? | A five-person team and a three-hundred-person company in one field have different rosters. The answer picks the one to mirror | the research brief for [roles.md](roles.md) |
| Who approves what? | `ask-first`: the user approves every write. `scoped`: a role writes freely in the places it owns and asks at the edges | `[studio] collaboration` |
| On what do projects of this kind differ in a way that changes paths, commands or the knowledge needed (platform, framework, toolchain, jurisdiction)? | Each such axis is a variant table. A studio that hardcodes one variant is wrong on every other | `[variants]` |

Also settle, with a default where the user has no view:

- **Process weight.** Add one `[[knob]]`, `process-weight`, with at least two values, read by every `[[skill]]` whose steps change with it. Ask what a small job must still do; the lightest value keeps exactly that. Leave the knob out only when the user says every job gets the same process.
- **Models.** The escalation order in `[models]`. Keep the skeleton's ladder unless the user names another.
- **Budgets.** `index_budget_kb` is what every session loads; `listing_budget_kb` is all descriptions together. Leave the defaults unless the user's agent tool has a smaller limit ([cross-agent.md](cross-agent.md)).

## Adopting a repository

Read before asking; ask only what the repository cannot answer.

1. List the top two levels of folders, the build and test configuration, the CI workflows and existing `AGENTS.md`, `CLAUDE.md` and `.claude/` content.
2. Places are the folders that exist. Record them as `[[area]]` rows as they are; a folder a command only writes to (a build output) is not one. Propose a move or a new folder only as a separate question.
3. Commands are the ones the build files and CI run. Record them in the variant row; write no command you have not seen there or been told.
4. Existing instruction files are the user's. Read them for rules and conventions to carry into the spec, and plan the merge with the user: `scaffold` never edits an existing `CLAUDE.md`, and fills an existing `AGENTS.md` only between markers copied from this skill's `assets/kernel/AGENTS.md`.
5. An existing `.claude/settings.json` is left alone; `scaffold` says so. Merge the hooks and deny rules into it by hand, with approval.

Whatever stays unknown goes in the spec as an `[[assumption]]` with `basis = "model"`, so it is listed at hand-over.
