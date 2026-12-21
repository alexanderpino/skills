# Decomposing the domain

Four maps turn a domain into a spec. Draw them in this order; each feeds the
next. The roster comes from [roles.md](roles.md) and is fitted to the maps here.
Keys and their meaning: [spec.md](spec.md).

## 1. Lifecycle: phases and gates

How does work of this kind go from idea to shipped and maintained? Use the
phase names the profession uses. For each phase, the question that ends it
("is the design buildable?", "is it fit to release?") is its **exit gate**, and
the role that answers that question in a real company owns the gate.

Rows: `[[phase]]`, `[[gate]]`. Every gate's verdicts include the could-not-look
value (`[studio] not_assessed`).

## 2. Artefacts: what gets made

Per phase, list what a professional team produces: documents, decisions, code,
data, assets, evidence that something works. For each: where it lives, which
role is accountable, and the sections a reviewer expects in it. Take the section
lists from the profession's own templates and standards where they exist, and
save those as sources.

Decide what counts as **evidence** per kind of work: what must exist before a
piece of work is called done (a passing test, a retained screenshot, a signed
review). Evidence is an artefact too.

Rows: `[[artefact]]`. An artefact with `sections` gets a template.

## 3. Places: who owns what

Every folder that holds work is an **area** with one owner. Start from the
artefact paths and the code layout; for a variant-dependent root write the
column, `{code_root}/gameplay`, never one variant's path.

Fit the roster to the map:

- Every area's owner is the role that would be accountable for it in the company you mirror.
- A role with no area, artefact, gate or workflow has no work here: drop it, or find what the map missed.
- An area nobody would own in a real company is usually two areas.

Rows: `[[area]]`, `[variants]`.

## 4. Failure modes: what the studio must prevent

Ask what goes wrong in this field that is expensive and that a generalist would
not see coming: the budgets, invariants, legal duties and classic mistakes of
the profession. Sources: the role evidence, post-mortems, standards, and the
user. Put each failure on the lowest rung that catches it reliably:

| Rung | Catches | Use when |
|---|---|---|
| Rule, scoped to paths | A mistake made while editing a file | The right way can be stated as checkable bullets for that place |
| Workflow step | A step skipped or done out of order | The work has an order that matters |
| Gate | A wrong decision to proceed | Someone accountable must weigh evidence |
| Hook | A write or command that must not happen, or context that must be restored | It can be told from the path or the command alone |
| `[[protect]]` | A write to a path nobody should hand-edit | Always wrong, no judgement needed |

One rule per group of paths with its own laws; the rule's owner is the area's
owner or someone reporting up to it. A rule that applies to one variant only
gets `when`.

Rows: `[[rule]]`, `[[hook]]`, `[[protect]]`.

## 5. Workflows

Derive the skill list from the maps, so nothing is made without a workflow and
nothing passes unreviewed:

| For | Kind | Typical |
|---|---|---|
| The project itself | `setup` | first-run onboarding; choosing or changing the variant |
| Each artefact | `authoring` | writes it with its owner, section by section |
| Each artefact someone must approve | `review` | reads it, reports findings, gives a verdict |
| Each phase with an exit gate | `gate` | collects the evidence and runs the gate |
| Work that crosses departments | `pipeline` | one per recurring kind of feature; names the order of the agents |
| Sizing and ordering work | `planning` | breakdown, estimate, schedule |
| Everything else | `utility` | status, what to do next, a router naming the others |

Each skill lists the agents it starts, the gates it runs, the artefacts it
reads and writes, and the settings it reads. Choose `invocation` per skill:
`model` only where the agent must reach it from a plain request, because every
such description is loaded in every session; `user` for the rest, with one
`utility` skill as the router that names them.

Each skill also lists the pack sets it reads (`packs`), and a script names the
skills that run it (`used_by`).

## 6. Knowledge, documents and scripts

From [research.md](research.md):

- **Packs.** One `[[pack]]` per researched case, grouped in a `set`, owned by the role that would be asked about that case. A workflow that starts from a case (setup, authoring, review) reads the set.
- **Documents.** One `[[doc]]` per practice that spans roles and is too long for a rule. Owned by the role accountable for that practice.
- **Scripts.** One `[[script]]` per fact a workflow needs from the repository and should not gather by hand each run: test results, counts, states of artefacts. A script reports what it saw; the workflow judges. Each gets a test.

Rows: `[[pack]]`, `[[doc]]`, `[[script]]`.

## 7. Settings

A setting exists when two projects in this domain should behave differently.
Each has one workflow that writes it and at least one that reads it. Start with
process weight; add a setting only for a difference the user has named.

Rows: `[[knob]]`.

## 8. Check the spec against itself

Run `validate`, then `coverage`. Work through every line `coverage` prints:

- `outside-area`, `rule-owner`, `rule-overlap`: the place map has a hole or two owners.
- `artefact-unproduced`, `artefact-unreviewed`, `phase-no-gate`, `phase-no-skill`, `gate-unused`: the workflow list has a hole.
- `role-idle`, `department-lead`: the roster does not fit the maps.
- `knob-unread`, `pack-unused`, `script-unused`: something nothing reads or runs.
- `role-unsourced`, `content-unsourced`, `assumption-unsourced`: evidence is missing; find it, or the user accepts the line.

## Size

A full studio is as large as the company it mirrors, and no larger. For a spec
meant to match a mid-size professional organisation, show the user each line
outside these ranges and ask whether it is intended: tier 1 roles outside two
to four; a department without exactly one lead; a lead with fewer than two or
more than five specialists; a supported variant with no `when` specialist; an
artefact without an authoring and a review `[[skill]]`; a phase without a gate.
Below a range, a discipline is usually missing; above it, roles are usually
split by seniority or by file.
