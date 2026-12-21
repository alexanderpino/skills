# Writing the bodies

`scaffold` leaves a stub comment wherever an author must write. A file is
written when no stub is left and it meets the anatomy for its kind. Replace each
stub with text; keep the headings and the `studio:` blocks.

## Where the content comes from

| Content | Source |
|---|---|
| What a role checks, weighs and hands over | Its saved role sources in `docs/reference/roles/`, the user, and the artefacts and places the spec gives it |
| Rules for a place | The failure modes from the decomposition, the user's conventions, the repository's existing code |
| Facts about a tool, API or standard that has versions | The pinned version's own documentation, saved under `docs/reference/`. Write none from memory; where no source is at hand, write `NOT SOURCEABLE: <what>` in the file and add an `[[assumption]]` |
| Section guidance in a template | The profession's own template or standard, if one was saved; otherwise the reviewer's questions for that section |
| Packs and reference documents | The sources saved in the research step ([research.md](research.md)) |

## Anatomy

**Agent.** Four parts, in the stub's order.
- Opening: who the role is, what it is there to get right, and which requests belong to which other role.
- Before you start: three to six questions. Each names a fact that changes the work.
- How you work: the practice of the job, as a senior would do it here: checks in order, trade-offs, hand-offs to named roles. The working agreement and the coordination rules are in `AGENTS.md`; an agent file points to nothing it can read there.
- Hand back: the reply's contents. A role that owns a gate lists its verdicts and the evidence for each.
- Done when: a reader could tell this role's file from its neighbour's without the title, and every role, path and artefact it names is in the spec.

**Rule.** Bullets a reviewer can check in the file, most costly mistake first, with the reason where it is not obvious. Leave out what the compiler, linter or formatter enforces. Done when each bullet can be marked followed or broken by looking at one file.

**Skill.** Numbered steps. Each agent is named at the step that starts it, with the brief it gets: the paths and sections to read, the question to answer, the file to write. Each step ends on a checkable condition. Each setting is read at the step it changes. A step that cannot run says so in the output. Review and gate skills end on exactly one verdict from the contract block. Done when every name in the contract block is used in a step, which `lint` checks, and a skipped step is visible in the output.

**Gate.** The inputs by path and section, the checks, and per verdict the evidence it needs. The could-not-look verdict names the missing input. Done when two people given the same inputs would reach the same verdict.

**Template.** Per section: what it must contain and how a reviewer tells it is complete. Done when an empty section and a complete one can be told apart.

**Pack.** Defaults, variants, pitfalls. Each default is one bullet: what to do, why, and when to break it. Every bullet traces to the pack's basis; one that does not is marked `NOT SOURCEABLE`. Done when a role handed this case could make its first ten decisions from the pack alone.

**Reference document.** Opens with when to read it. States each practice with its source. Done when no statement about the field stands without a source or a `NOT SOURCEABLE` mark.

**Script.** Write the test first and see it fail, then the script. It prints facts and the number of items it looked at, exits non-zero when it could not look, and gives no score. Done when its test passes on a normal, an empty and a missing input.

**Hook.** Follow the header in the stub: leave at once when the call is not the hook's business, exit 2 with a reason on stderr to block, and print what was seen. Test it with a JSON payload on stdin before calling it written. The rules for any check: `.claude/docs/checks.md` in the project.

## Waves

Write in this order, one wave at a time, and show the user each wave before the
next:

1. Tier 1 roles, and the gates they own.
2. One department per wave: its lead, its specialists, the rules they keep.
3. Templates, then the remaining gates.
4. Packs, one set per wave, and reference documents.
5. Scripts, each with its test.
6. Workflows, one phase per wave; pipelines last, when the roles, packs and scripts they use exist.
7. Hooks.

Per wave: write, run `studio.py lint --allow-stubs`, fix what it
reports, show the user the files and what is unsourced in them, and record the
wave in the checkpoint. `status --files` lists what is left.

Waves that do not read each other's output can be written at the same time by
separate agents. Give each one brief: this file, the spec rows for its wave, the
role sources for its roles, the files it must write, and the instruction to
return when `lint --allow-stubs` reports nothing for those files. Check what
comes back yourself before showing it.

## Load test

`lint` shows the files agree with the spec. It does not show an agent tool
loads them. In a fresh session started in the project folder, ask:

1. "Which roles exist here, and who settles a technical conflict?" The answer must match `.claude/docs/roster.md`.
2. "I am about to edit `<a path under a rule>`. What applies?" The answer must cite that rule.
3. Start one workflow by name and stop after its first step.

Report each as passed, failed, or not run. A load test that was not run is
reported as not run.
