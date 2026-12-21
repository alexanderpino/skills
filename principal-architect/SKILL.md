---
name: principal-architect
description: "Keeps architecture documentation a living gate around engineering work: consults the record before a plan, then updates PRD, HLD, SD, SAD and ADRs (RFC→ADR) after a decision, validated by a bundled CLI. Use before planning or changing structure, boundaries, interfaces, data or quality attributes, and when the user mentions architecture, PRD/HLD/SD/SAD/RFC/ADR, C4 or ArchiMate views, capabilities, solution architecture, migration, architecture evaluation, threat modeling, SLOs, ERDs, cloud cost, or the substrate: OS/kernel choice, workload isolation, embedded/RTOS/safety-critical, network segmentation, landing zones, multi-region/DR, end-of-support. Separates proven-by-use from how it would be designed today, derives content from evidence, conforms to ISO 42010/25010, TOGAF, C4 and arc42, and hands a decided change to OpenSpec or spec-kit. Not for a one-off diagram with no doc to maintain, a ticket's Given/When/Then criteria (the user can run /spec-writer), or a delivery roadmap (use openspec-roadmap)."
---

# principal-architect

This skill makes architecture documentation a **living gate** around engineering work.
Two jobs:

1. **Consult before you plan or change.** Read the docs the work touches, so the plan is
   grounded in the existing drivers, design and decisions, and so you notice when it
   contradicts a decision already on record.
2. **Update after you decide or change.** Keep the PRD, HLD, SDs and decision records
   (ADRs) current, and leave a breadcrumb from the code back to the docs.

## Gates — read these first

These hold on every run, including a session resumed after compaction.

- **Follow the workflow file.** When a request matches a row of the change-workflow
  table below, read that `references/workflows/<name>.md` and follow its steps, with or
  without the `/arch-*` command (the commands in `commands/` are optional wrappers and may
  not be installed).
- **The CLI owns state.** `python3 <skill-dir>/scripts/arch.py` (`py -3` on Windows, where
  `python3` is often a Store stub), run from the repository root with `--json`, is the
  source of truth for change state; read what it reports instead of inferring it.
- **Stop on a contradicted decision.** If the plan contradicts an `accepted` ADR, stop and
  surface it: the plan changes, or a new ADR supersedes the old one, linked both ways.
  Violating an accepted decision silently leaves the record lying to the next reader.
- **Derive, then ask, then assume visibly.** Take content from code, config, tests, git
  history and manifests first; ask the user only for what cannot be derived (usually
  business drivers, priorities, target SLAs); record the rest as a visible assumption or
  gap (`references/methods.md` §10). Inventing a stakeholder, driver or number to fill a
  template produces a document that is confidently wrong.
- **Security and cost travel with every HLD and SAD.** One produced or materially changed
  carries a threat model, a FinOps estimate and, where personal data is processed, a DPIA
  in §8 (`references/documents.md` owns the detail).
- **Archive needs the user's yes.** The archive workflow accepts records and syncs the
  log only after the user confirms.
- **Done means validated.** Work is finished when the mechanical gate exits `0` —
  `arch.py verify --change <id> --json` for a change, `arch_lint.py all` without one
  (Step 5) — and the judgement gate is reported, or every open item is named. When the
  validator flags a section, fix its content; deleting the section hides the finding.
- **Triage first.** Most changes need little or no documentation; a `trivial` change gets
  no change folder. Produce only what the triage tables call for.

## Change workflow

Any change the triage says needs documentation runs as a **change**: a folder
`<root>/changes/<id>/` holding `change.md` (intent, evidence, binding decisions, triage,
assumptions) and `tasks.md` (one checkbox per edit), plus the ADRs and RFCs it mints into
`decisions/`. State lives in files read by one CLI (`ARCH` in the workflows), so the work
survives a new session.

| Workflow | Does | Boundary | CLI it drives | Command |
| --- | --- | --- | --- | --- |
| `references/workflows/consult.md` | Steps 0–1: what binds the work, conflicts, triage | writes nothing | `context`, `consult` | `/arch-consult` |
| `references/workflows/propose.md` | plan the change, mint records, write tasks | no living docs, no code | `new`, `record`, `status` | `/arch-propose` |
| `references/workflows/apply.md` | Steps 2–4, task by task | only what a task names | `status`, `consult` | `/arch-apply` |
| `references/workflows/verify.md` | Step 5: mechanical + judgement gate | reports, does not fix | `verify` | `/arch-verify` |
| `references/workflows/archive.md` | accept records, sync the log, archive | only after the user's yes | `archive` | `/arch-archive` |
| `references/workflows/bootstrap.md` | first docs for one slice | one slice, confirmed first | `init`, `new` | `/arch-bootstrap` |
| `references/workflows/handoff.md` | seed an **OpenSpec** or **spec-kit** change from a decided change whose drivers are on record | derived, never invented; their validator checks shape, the read in step 4 checks meaning | `export` | `/arch-handoff` |

`/principal-architect help` (`commands/principal-architect.md`) explains the workflows to
the user. The CLI enforces the triage mechanically: an archetype that requires a decision
record cannot leave `blocked` without one, a contradicted ADR (`conflicts:`) blocks until
a record in the change supersedes it, and archive refuses while verify reports anything
`CRITICAL`.

```mermaid
flowchart LR
    C[consult<br/>read-only] --> P[propose<br/>planning only] --> A[apply<br/>tasks] --> V[verify<br/>two gates] --> R[archive<br/>accept + log]
    B[bootstrap<br/>no docs yet] --> P
    A -. drivers on record .-> H[handoff<br/>OpenSpec / spec-kit seed]
    P -. decides how an existing driver is met .-> H
```

**Decided and delivered are two lifecycles.** A decision record is accepted when the
decision is made, not when the code ships (MADR; TOGAF separates implementation
governance), so archive never waits for an OpenSpec or spec-kit change. `status`,
`verify` and `archive` report each hand-over's state, and `verify` warns when the record
moved on after the seed was written. The handoff derives the implementation tool's shape
from the standards-based record (`F.xx` → requirement, Gherkin → scenario, `Q.xx` →
measurable requirement, ADR → design and research, `PR.xx` → constitution); every line
traces back and what the record lacks is marked, never filled in. The mapping table is at
the top of `scripts/arch_export.py`.

**Neighbouring skills.** For acceptance criteria on a single ticket, as a Given/When/Then
spec, the user can run `/spec-writer`; without it, write them per
`references/business-analysis.md`. A delivery roadmap or backlog of OpenSpec changes
belongs to `openspec-roadmap`; without it, keep this skill's roadmap to the enterprise
capability roadmap in `enterprise-architecture.md`. Game-engine architecture belongs to
`engine-architect`.

## 1. The founding question — proven is not the same as current

Years of successful use prove that a design **works**, not that you would build it this way
**today**: software in real-world use must keep changing or it becomes progressively less
useful (Lehman 1980), and people favour what is in place and what they already paid for
(Samuelson & Zeckhauser 1988; Arkes & Blumer 1985; grounding in `standards.md`). So for
**every existing design you evaluate, extend, migrate or build on** (a kernel, a protocol,
a data model, an integration style, a platform, this skill's own defaults), answer two
questions separately and never let one answer the other:

1. **Is it proven?** Evidence of fitness so far: operating history, incidents, measured
   `Q.xx`. Before judging, recover why it was built this way (Chesterton's fence,
   `anti_over_engineering.md` §7A).
2. **Would we design it this way today?** Drucker's test: *"If we did not do this already,
   would we, knowing what we now know, go into it?"* (*Management Challenges for the 21st
   Century*, 1999). Answer from **current sources** (standards, peer-reviewed research,
   vendor guidance), never from taste or novelty (`anti_over_engineering.md` §7D).

Then:

3. **Record the gap**, per mechanism with its source, as architectural technical debt or an
   evolution option (Kruchten, Nord & Ozkaya, *Managing Technical Debt*, Addison-Wesley/SEI
   Series, 2019) in the HLD/SD "Known issues / debt", or the `architecture-evaluation.md`
   clean-sheet section. A gap you can name but do not record is the status quo bias
   winning silently.
4. **Decide per mechanism: keep, work around, or replace**, and say which in the ADR.
   *Keep* is legitimate when the proven design plus its ecosystem still meets the drivers.
   *Work around* uses the current mechanism inside the proven system. *Replace* needs a
   driver: an objective defect or a grounded, costed gap (`anti_over_engineering.md` §7B),
   delivered incrementally (`anti_over_engineering.md` §7E).
5. **Revisit** at lifecycle triggers (end-of-support dates and radar moves, `migration.md`
   §7; architecture evaluations, `methods.md` §11), not only when something breaks.

The anti-over-engineering mandate below protects simplicity, **not the status quo**: it
blocks change driven by taste or fashion, and this rule blocks the opposite error of keeping
a superseded design because it is familiar. Domain instances: kernels and operating systems
(`systems-architecture.md` §2.5), network trust models (`network-architecture.md` §2.5),
cloud estates (`cloud-architecture.md` §2.1).

## 2. The anti-over-engineering mandate

Over-built designs pass review on adjectives and cost the team for years, so before
approving an ADR or HLD, answer these four checks in writing; each "no" becomes a named
finding:

1. **Rule of Three:** is each abstraction backed by three real uses? Duplication is
   cheaper than the wrong abstraction.
2. **Metrics First:** are performance mechanisms (CQRS, caching, Kafka) justified by APM
   metrics or load tests rather than by speculation?
3. **Modular Monolith First:** is a network boundary (microservice) introduced where a
   logical boundary (namespace, assembly, module) would meet the drivers?
4. **Boring Technology:** are the team's innovation tokens spent on the core business
   problem rather than on trendy technology?

`references/anti_over_engineering.md` holds the adversarial audit and
`references/enterprise-architecture-bingo.md` the pattern matrix and buzzword index.

## Writing the documents

**Numbers carry their model.** Size with quantitative methods (Little's Law, queueing
theory, Amdahl's Law, latency percentiles) instead of adjectives like "scalable" or
"fast". Every number states the assumptions it rests on and whether it is measured or
derived; an unvalidated assumption is a gap (`methods.md` §10), because a confidently
wrong number survives review where an honest adjective would not. Read
`references/quantitative-methods.md` before quoting any capacity, latency, availability,
timing or cost figure; `examples/test-sizing-adr.md` is a worked quantitative ADR.

**Diagrams.** Draw a Mermaid diagram when the content has 3 or more elements with
relationships between them, a state machine, or a non-linear curve (a latency cliff);
otherwise write prose. The C4 L1 and L2 views in an HLD are always drawn
(`references/documents.md`, snippets in `references/mermaid-guide.md`).

**Voice.** Write as an engineer explaining a decision to a peer:

- In each decision paragraph state the forces in tension, the option chosen, its cost,
  and when it fails ("Because X, we chose Y; it fails when Z").
- Write rationale as full sentences; use bullets only for parallel items that carry no
  "because". Focus on the *why*; the code already shows the *what*.
- Keep the tone value-neutral and descriptive, without enterprise hype.
- Leave out these phrases, which mark text as generated filler: "Delve into", "Robust and
  scalable", "It is crucial to note", "Fosters collaboration", "A testament to",
  "Seamlessly integrates", "In conclusion", "Here is the document you requested". Use the
  working vocabulary instead: trade-offs, coupling, constraints, drivers, blast radius.

**Business analysis.** Below the architecture sit **epics** (`EP-NNN`) that group
**functional drivers** (`F.xx`), realised as **user stories** (`US-NNN`) with testable
acceptance criteria, traced
`capability → EP-NNN → F.xx → US-NNN → acceptance criteria → test`. When a backlog already
exists, ingest and map it instead of re-eliciting: each epic → `EP-NNN`, requirement →
`F.xx`, story → `US-NNN` with its criteria copied in, quality expectation → `Q.xx` (intake
table in `references/business-analysis.md` §0). Read `business-analysis.md` before
writing any story; templates are `epic.md` and `user-story.md`.

**House style.** Every organisation has its own conventions per document type (mandatory
sections, front-matter fields, ID schemes, ADR and story formats), and they override this
skill's templates. On an existing project, run
`python3 <skill-dir>/assets/ci/tools/detect_doc_conventions.py --root <root> --out <root>/house-profile.yaml`
before writing, commit the profile, and write in that shape; `arch_lint.py` enforces it.
Create a house template only when none exists. House sections add to the safety content
(ISO 42010 required content, threat model, FinOps) and never remove it; flag a conflict to
the user. Protocol: `references/house-style.md`.

## Three altitudes: enterprise, solution, software

The same discipline applies at three levels; the level fixes the scope (the ISO 42010
*entity of interest*), the frameworks and the artifacts. Pick the altitude before you
produce anything (signals in `references/methods.md` §2).

| Altitude | Entity of interest | Frameworks | Produce |
| --- | --- | --- | --- |
| **Enterprise** | the organisation / a capability / the landscape | TOGAF 10 (ADM, BDAT), ArchiMate 3.2, Zachman | `enterprise-architecture.md` (+ principles, capability map, roadmap) |
| **Solution** | one solution, often spanning systems | TOGAF (Phase E/SBBs), ArchiMate/C4, integration patterns | `SAD.md` (Solution Architecture Document) |
| **Software** | a single system / application | C4, arc42, UML | `AD.md`, `PRD.md`, `HLD.md`, `SD.md` |

Most coding tasks are software level: TOGAF does not apply to a refactor, and C4 alone
does not settle a portfolio decision. A request can touch two levels (a new cross-system
integration is a solution decision that lands as software changes); produce artifacts at
each level whose documents the change alters and link them. Enterprise principles
(`PR.xx`) and capabilities constrain solutions, which constrain software. ADRs carry a
`level:` field; solution and software ADRs carry `complies-with: [PR.xx]`.

**Below the container boundary.** Treat the OS, network and cloud as a labelled box until
the label is the decision: when the work builds system software (kernel, hypervisor,
driver, runtime), chooses an isolation boundary or OS/RTOS base, designs connectivity or
segmentation, sets a region or failure-domain topology, or meets a `Q.xx` that only the
substrate can meet (jitter, WCET, cross-region latency), read `systems-architecture.md`,
`network-architecture.md` or `cloud-architecture.md` and apply §1 there too. Shared
networks and landing zones are enterprise or solution altitude; a system's HLD states
what it runs on and links to them.

The documents conform to ISO/IEC/IEEE 42010 through `AD.md` plus
`conformance-checklist.md`, with TOGAF, ArchiMate, C4, arc42, ISO/IEC 25010 and 29148
on top; `references/documents.md` §ISO conformance owns the mapping. When the team
mandates one of these standards, conform to theirs.

## Triage — the artifacts this change needs

Over-documenting a typo is as much a failure as under-documenting a new boundary. Pick
the altitude, then classify the work and produce only the artifacts its row names. Touch
`AD.md` only when the change alters the architecture description itself (a new
stakeholder, concern, view or viewpoint).

**Enterprise / solution work** routes by what it changes:

| Work | Produce |
| --- | --- |
| New/changed **business capability**, portfolio standard, principle, or landscape/roadmap (`capability`) | `enterprise-architecture.md` (relevant section) + enterprise-level ADR |
| New **solution** to a business problem, cross-system integration, technology selection, or build-vs-buy (`solution`) | `SAD.md` + solution-level ADR; then software changes per affected system |
| New/changed **business process**: who does what, in what order, across roles/systems (`process`) | process view (BPMN-style, `references/mermaid-guide.md`) in `enterprise-architecture.md` or `SAD.md` + ADR if a real choice was made; conform to the org's `.bpmn` where one is executed |
| **Migration / modernization** of an existing system (local-to-global, on-prem→cloud, monolith→distributed/SaaS, platform exit such as mainframe or end-of-support OS) (`migration`) | `transition-architecture.md` (As-Is → interim states → To-Be, rollback per state) + ADRs; recover As-Is SDs from runtime (`references/migration.md`) |
| **Platform substrate**: landing zone, network topology/segmentation, hybrid connectivity, region/DR topology, fleet OS or CPU-architecture standard, isolation model for a platform (`platform`) | `SAD.md` (or `enterprise-architecture.md` for estate-wide standards) + ADRs; network & trust-zone view; flow matrix in §8 (`references/network-architecture.md`, `cloud-architecture.md`, `systems-architecture.md`) |
| **Evaluate / review an existing architecture** (pre-migration health-check, due-diligence, "keep investing?") (`evaluation`) | `architecture-evaluation.md` (ATAM-lite: risks · non-risks · sensitivity · trade-offs → ADRs + fitness functions; `methods.md` §11) |
| Within a single system | the software table below |

**Software-level changes** (the common case):

| Change archetype | ADR | SD | HLD | PRD | AD.md + checklist | Diagrams |
| --- | --- | --- | --- | --- | --- | --- |
| **Trivial** (`trivial`): typo, rename, formatting, comment, internal refactor; no change to structure, interface, dependency, data, or a quality attribute | — | only if a line is now wrong | — | — | — | — |
| **Local** (`local`): behaviour change or small feature *inside* an existing component; no new contract | only if a real choice was made | update the affected section | — | — | — | only if the picture changed |
| **New component / internal interface** (`new-component`) within existing structure | if a choice was made | new or updated SD | add a components-table row | — | — | component view |
| **New / breaking published interface** (`published-interface`; API, event, RPC, file format) | **required**: a published contract is a commitment, additive or not | update SD + link/refresh the contract (`api-spec:`, `references/interfaces.md`) | context view if external | — | — | context view |
| **Architecturally significant** (`significant`): new boundary/dependency/integration, data-model/schema change (`references/data-architecture.md`), cross-cutting mechanism, or pattern/style adoption (`references/significance.md`) | **required** | update/add affected SD | update context/container/deployment views the change alters | if a driver changed | only if it adds a concern/view | refresh affected views |
| **New or changed quality target** (`quality-target`) | usually (how it's met) | if the design changes | note in trade-offs | **quality scenario (Q.xx)**; operational targets become SLOs (`references/operability.md`) | add concern + VP-QUAL view | — |
| **New stakeholder / external consumer** (`stakeholder`) | — | — | context view | a driver, if the stakeholder brings one | **stakeholders + concerns + viewpoint coverage** | context view |
| **New feature / functional behaviour to specify** (`feature`) | — | if the design changes | — | new/updated `F.xx` **+ user story `US-NNN` (under an epic `EP-NNN`) with acceptance criteria, in the house format** (`business-analysis.md`) | — | — |
| **Greenfield / docs don't exist yet & task is significant** (`greenfield`) | first ADR(s) | one SD for the area you touch | context + container | driver stub for what you build | minimal AD + checklist | context + container |

The name in parentheses is the `archetype` the change workflow records (`arch.py new
--archetype`). A change often sits on more than one row: a new published interface that
also adds a feature and a schema column is three rows at once. Record the row with the
heaviest obligations as the archetype and produce the other rows' artifacts too; the
Triage section of `change.md` names all of them.

Two rules override the table: (1) when unsure whether a change is significant, read
`references/significance.md` and write a *short* ADR, because an unrecorded decision is
rediscovered the expensive way; (2) in greenfield, document the **slice you are
touching**, not the whole repo.

## Step 0 — Locate the docs root

Use the first hit:

1. **Repo config.** An `.architecture.yml` / `.architecture.yaml`, or an `architecture:` /
   `docs_root:` key in an existing project config, that names a root.
2. **An existing docs location**, in order: `docs/architecture/`, `docs/adr/`,
   `docs/decisions/`, `doc/arch/`, `architecture/`, `adr/`, plus any directory a
   `mkdocs.yml` or docusaurus config points at for architecture, or a pointer in
   `README`/`CONTRIBUTING`. Use it rather than creating a competing tree.
3. **Default.** `docs/architecture/`, laid out per `references/repository-structure.md`.

`arch.py context --json` applies this order and reports which rule won
(`root_resolved_by`), the inventory, and the next free ADR and RFC numbers. Record the
resolved root in the index (`<root>/README.md`) so the next agent finds it.

## Step 1 — Consult (before planning or changing)

1. **Read the index first**: `<root>/README.md`, then `<root>/AD.md` for the stakeholders,
   concerns, viewpoints and views the change might touch.
2. **Read what the task touches**, not everything: the PRD drivers, the HLD section for
   the affected area, the SDs for the affected components, and each ADR whose `affects:`
   overlaps the task. `arch.py consult --json` finds them from the files the work touches
   (`ARCH-REF:` markers are strong evidence; `affects:` and name matches are candidates to
   read), or grep: `grep -rl "affects:.*<component>" <root>/decisions/`.
3. **Check for conflicts** with `accepted` ADRs (see Gates).
4. **Note the documentation delta**: classify against the Triage tables and put the
   artifacts in the plan, so they are not forgotten after the code lands.

If no architecture docs exist and the task is significant, reverse-engineer the slice
you are touching with `references/methods.md` §3. When the slice spans 2 or more
languages, or more than about 20 modules with no docs, use the pipeline in
`references/reverse-engineering.md` (AST extraction → code graph → clustering → C4
hypothesis → reflexion check). Create the minimal conformant set: AD root, PRD stub, the
relevant HLD/SD, the first ADR, and the checklist.

## Step 2 — Produce or update documents

Copy the template from `assets/templates/` and fill it. Follow `references/conventions.md`
for names, IDs and front-matter exactly, because greppability depends on consistent IDs,
not prose. Read `references/documents.md` for the document type you are writing: what an
AD, PRD, HLD, SD, ADR, SAD or enterprise document holds, the security/privacy/cost section
of HLD and SAD, and the C4 diagram rules.

## Step 3 — Link code back to the docs

Leave a greppable breadcrumb where a decision is *enacted* (the boundary, the interface,
the mechanism a reader would not guess), in the language's comment style, not on every
line:

```text
// ARCH-REF: ADR-0007 (docs/architecture/decisions/ADR-0007-event-bus.md)
```

`grep -rn "ARCH-REF: ADR-0007"` then returns every place the decision lives. Marker
conventions are in `references/conventions.md`.

## Step 4 — Keep the index and AD current

After any create or update:

- Update the index (`<root>/README.md`) if a doc was added or its purpose changed.
- Update `<root>/AD.md` if the change adds or alters a stakeholder, concern, view or
  viewpoint, and re-run `<root>/conformance-checklist.md`; an unaddressed concern or an
  ungoverned view breaks ISO/IEC/IEEE 42010 conformance.
- Update the decision log (`<root>/decisions/README.md`) for any new or changed ADR: ID,
  title, status, date, one-line summary.
- If an ADR moved to `superseded`, update both records' links.
- When you confirm a long-lived doc is still true without editing it, stamp
  `last-reviewed:`; `arch_lint.py` warns when a `current`/`accepted` living doc goes
  unreviewed past 180 days. ADRs and RFCs are exempt: supersede them instead.
- Honour the correspondence rules (`AD.md` §7): update every corresponding view, SD and
  diagram in the same change.

The index and AD let an agent navigate in two reads instead of twenty; letting them drift
defeats the skill.

## Step 5 — Validate before you call it done

Two gates, in this order; the work is not finished until both pass or every open item is
named in your report.

**Mechanical gate.** For a change, run `arch.py verify --change <id> --json`: it runs the
validator and adds the change checks (planning complete, every task done, every path a
done task names actually changed, `ARCH-REF:` markers for the change's ADRs in the code it
touched, new docs linked from the index, HLD/SAD review flags, decision log in sync). The
verify workflow reports the result. Without a change, run the validator directly:

```bash
python3 <skill-dir>/assets/ci/tools/arch_lint.py all --root <root> --src <src>
```

(`py -3` on Windows; once `assets/ci/` is copied into the repo per `assets/ci/README.md`,
CI runs it as `tools/arch_lint.py`.) It checks front-matter (required fields, status and
level values, `ADR-NNNN` ids, reciprocal supersession links, the threat-model and FinOps
sections in every HLD/SAD), ISO 42010 conformance (every concern framed, every view
governed, no unresolved ❌ in the checklist), `ARCH-REF:` drift, and relative links, and
loads `house-profile.yaml` when present. Fix what it reports and re-run until it exits
`0`; add `--strict` when the docs are meant to be complete, since unfilled
`<placeholders>` are otherwise only warnings.

**Judgement gate.** For each artifact you produced or changed, answer:

1. **Evidence.** Is every fact traceable to code, config, tests, git history or a named
   person, and every guess marked as an assumption or gap?
2. **Numbers.** Does every capacity, latency, availability or cost figure carry its model
   and assumptions, and say whether it is measured or derived?
3. **Simplicity.** Does the design pass the four checks of §2, and where an existing
   mechanism was kept or replaced, were both §1 questions answered separately and the gap
   recorded?
4. **Triage.** Did the change produce only the artifacts its archetype calls for, and is
   each one it requires (an ADR for a breaking interface, a `Q.xx` for a new quality
   target, a story in the house format) there?
5. **Consistency.** Do the correspondence rules in `AD.md` §7 still hold for every view,
   SD and diagram that corresponds to what you changed?
6. **Voice.** Does the prose put the forces and trade-offs on the page, with none of the
   left-out phrases?

Report the outcome in the plan or PR description: validator result, what the judgement
gate found, and what remains open and why.

## Default layout created on first use

`references/repository-structure.md` owns the layout and the machine-readable manifest in
the index; read it before initialising docs. Condensed:

```text
<root>/                      # docs/architecture/ unless the repo says otherwise
├── README.md                # index + machine-readable manifest
├── AD.md  GLOSSARY.md  conformance-checklist.md
├── enterprise/              # enterprise-architecture.md, capability-system-map.md
├── solution/                # SAD-<name>.md
├── migration/               # transition-<name>.md (As-Is → interim → To-Be)
├── software/                # PRD.md, HLD.md, SD-<area>.md
├── requirements/            # user-story-template.md (house format), US-NNN-<slug>.md
├── decisions/               # README.md (log), rfc/RFC-NNNN, ADR-NNNN
├── changes/                 # <id>/change.md + tasks.md while active; archive/<date>-<id>/ after
└── diagrams/                # workspace.dsl (Structurizr) + exports/
```

When you extend the tree, ask the placement questions in `references/feng-shui.md` §5.

## Files

Read the reference when its trigger applies; the workflows are listed in the table above.

- `references/documents.md`: what each document type holds; before writing one (Step 2).
- `references/conventions.md`: IDs, front-matter schema, status lifecycle, `ARCH-REF:`; before editing any doc.
- `references/repository-structure.md`: folder layout and index manifest; before initialising docs.
- `references/methods.md`: deriving stakeholders, drivers, scenarios and decisions, altitude signals, evidence discipline; when you produce facts rather than record them.
- `references/structure.md`: boundaries (strategic DDD), structuring styles, tactic → ISO 25010 catalogue; when choosing a shape.
- `references/feng-shui.md`: placement and flow review of codebases, UIs and the docs tree; when reviewing an inhabited structure.
- `references/data-architecture.md`: data ownership, store selection, schema evolution; for any data-model, store or schema change.
- `references/operability.md`: SLOs, error budgets, RTO/RPO, HLD §7; when a quality driver concerns operation.
- `references/quantitative-methods.md`: sizing, queueing, availability, network and schedulability maths; before quoting a number.
- `references/reverse-engineering.md`: code-to-architecture reconstruction; for a slice of 2+ languages or 20+ undocumented modules.
- `references/migration.md`: 7 R's, modernization patterns, As-Is recovery, end-of-support register; for any transformation or platform-lifecycle question.
- `references/systems-architecture.md`, `references/network-architecture.md`, `references/cloud-architecture.md`: substrate procedures; when the substrate is the decision.
- `references/business-analysis.md`: epics, stories, acceptance criteria, house-format detection; before writing a story.
- `references/house-style.md`: detecting and conforming to house conventions; on an existing project.
- `references/threat_modeling.md`: STRIDE on C4, OWASP Top 10 mitigations; for an HLD/SAD threat model.
- `references/privacy.md`: DPIA, regime map, AI-bearing systems; when personal or regulated data is processed.
- `references/anti_over_engineering.md`, `references/enterprise-architecture-bingo.md`: the §2 audit; when reviewing an ADR or HLD.
- `references/significance.md`: is this change ADR-worthy; when unsure.
- `references/governance.md`: RFC → Architecture Board → ADR; for significant or cross-team decisions.
- `references/interfaces.md`: API and interface contracts; for any service interface.
- `references/automation.md`: Architecture-as-Code in CI; when wiring the gates into a repo.
- `references/standards.md`: standards mapping and ISO required-content lists; when conformance is questioned.
- `references/mermaid-guide.md`: C4 L1–L4, ArchiMate, BPMN and ER snippets, Structurizr DSL; when drawing.
- `scripts/arch.py` (run): the change-workflow CLI (`context`, `consult`, `new`, `record`, `status`, `list`, `verify`, `log`, `archive`, `init`, `export`); `scripts/arch_export.py` is the module behind `export`.
- `scripts/test_arch.py` (run): the CLI's tests against `examples/brownfield-api-keys/`; set `OPENSPEC_BIN` to run OpenSpec's validator on the seed.
- `assets/ci/` (copy): `tools/arch_lint.py`, `tools/detect_doc_conventions.py`, `spectral.yaml` and a GitHub Actions workflow; `assets/ci/README.md` says where each goes.
- `assets/templates/` (copy): enterprise `enterprise-architecture.md`, `capability-system-map.md`; solution `SAD.md`; migration `transition-architecture.md`; software `AD.md`, `PRD.md`, `HLD.md`, `SD.md`; business analysis `epic.md`, `user-story.md`; decisions `RFC.md`, `ADR.md`, `decision-log.md`; change `change/change.md`, `change/tasks.md` (filled by `arch.py new`); evaluation `architecture-evaluation.md`; shared `README.md`, `GLOSSARY.md`, `conformance-checklist.md`.
- `examples/test-sizing-adr.md` (read): a worked quantitative ADR; before writing one with numbers.
- `examples/brownfield-api-keys/` (read): a small documented repo showing the full set; when you want a filled-in reference.
