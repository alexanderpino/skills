# Documents — what each artifact holds

Read this when Step 2 of `SKILL.md` has you create or materially change a document, and
pick the section for that document type. Naming, IDs and front-matter are owned by
`conventions.md`; the templates are in `assets/templates/`. Fill a template; do not paste
it empty.

## ISO conformance

The documentation model follows recognised standards rather than a bespoke format, and is
built to conform to them, not merely allude to them. The **`AD.md`** root delivers the
required content of an Architecture Description per **ISO/IEC/IEEE 42010:2022** (whose
*entity of interest* is what unifies the three altitudes), audited by
**`conformance-checklist.md`**. Create and maintain both for any project that needs
ISO-conformant docs. The PRD, HLD, SD, ADRs and glossary hold the *content of the views*;
`AD.md` supplies the *required structure* (stakeholders, concerns, viewpoints, views,
correspondences, decisions) that makes the set conformant.

On top of that: **TOGAF 10 + ArchiMate 3.2** for enterprise, **C4 + arc42** for software,
**ISO/IEC 25010:2023 + SEI/ATAM** for quality, **ISO/IEC/IEEE 29148** for requirement
quality, and **Nygård's ADR format** (MADR-compatible) for decisions at every level. The
driver-based framing is adapted from the Cambridge *Managing Software Architecture*
method. `standards.md` holds the full mapping and the required-content lists. When the
team already mandates one of these standards, conform to theirs.

## Enterprise and solution documents

- **`enterprise-architecture.md`** *(enterprise)*: the TOGAF-structured Architecture
  Definition Document: vision, principles (`PR.xx`), business capability map, the BDAT
  landscape (baseline → target → gap), roadmap, building blocks. ArchiMate-style views
  via mermaid (`mermaid-guide.md`). It often lives in a central EA repository; from a
  system repo, link to it rather than copying it.
- **`SAD.md`** *(solution)*: the Solution Architecture Document: problem and context,
  end-to-end **option analysis + selected option** (with a `level: solution` ADR),
  integration architecture, technology selections (vendor and product choice lives here),
  solution-wide NFRs (ISO 25010), deployment, risks, and traceability up to capabilities
  and down to each system's HLD.

Both are 42010-conformant (their entity of interest is the enterprise or the solution)
and feed the same `decisions/` log and `conformance-checklist.md`. How to derive their
content (capability maps, landscape inventory, option and build-vs-buy analysis) is in
`methods.md` §4.

## AD — Architecture Description (`AD.md`, the ISO/IEC/IEEE 42010:2022 root)

Address every required-content clause; a brief answer is fine, an empty one breaks
conformance: identification, **stakeholders**, **concerns** (each framed by at least one
viewpoint), the **viewpoint catalogue**, the **views** (each governed by exactly one
viewpoint and realised in the HLD, SD, PRD or decisions), **correspondence rules and
known inconsistencies**, and **decisions with rationale**. The HLD and SD diagrams *are*
the views named here; keep their `realizes-views:` front-matter pointing back to `AD.md`
§6. Whenever you add a stakeholder, concern, view or significant decision, update `AD.md`
and re-run the checklist.

## PRD — Product Requirements Document (`PRD.md`)

The *why* and *what* (arc42 §1–2 and §10), as stable, referenceable IDs:

- **Business drivers** `B.xx`, **functional drivers** `F.xx`, **quality drivers** `Q.xx`.
  Use the RFC 2119 keywords (`MUST`/`SHOULD`/`MAY`) so the obligation level is exact
  (ISO/IEC/IEEE 29148).
- A quality driver names the **ISO/IEC 25010:2023** characteristic it targets and is
  written as the SEI/ATAM **6-part quality attribute scenario** (source · stimulus ·
  environment · artifact · response · **response measure**) with a **means of
  verification**, then prioritised in a quality/utility tree. This is what makes it
  testable. See the template and `standards.md`.

Write one PRD per project, or per bounded product area in a monorepo.

## HLD — High-Level Design (`HLD.md`)

The system shape (arc42 §3–8): C4 **Context**, **Container** and **Deployment** views in
mermaid, the major components and their responsibilities, the main runtime flows, the
cross-cutting concerns, and the key trade-offs. For anything run in production the
cross-cutting concerns include **operability** (SLOs over SLIs, RTO/RPO, observability;
`operability.md`). The container-level building-block view is the one part arc42 marks
mandatory, so an HLD without it is incomplete. Link the ADRs that produced this shape.
Write one HLD per system or service.

## SD — Software Design (`SD-<area>.md`)

The detailed design of a component, module or feature: C4 **Component** view,
**sequence** diagrams for interactions a reader cannot infer from the component view,
data structures, interfaces, error and edge handling, and links to the ADRs and PRD
drivers it satisfies. Write one SD per component that has its own interface or that an
ADR's `affects:` names, and split an SD that passes about 300 lines.

## ADR — Architecture Decision Record (`decisions/ADR-NNNN-slug.md`)

**Nygård format** by default, one decision per file: *Title · Status · Context · Decision
· Consequences*, plus searchable front-matter (arc42 §9). It is MADR-compatible: when two
or more options were actually evaluated, add MADR's optional sections (decision drivers,
considered options, pros and cons, confirmation); the template marks them optional, so
the format does not change. Status holds only the state identifier.

Significant or cross-team decisions follow the **RFC → Architecture Board → ADR**
lifecycle (`governance.md`): an `RFC.md` is opened for comment and, on approval, becomes
the ADR (`derived-from-rfc:`). The decision log `decisions/README.md` indexes them. Status
transitions and supersession rules are in `conventions.md`.

An ADR does not carry the threat model, the FinOps matrix or the review flags; those
belong to the HLD or SAD (next section). When a decision carries a significant residual
security, privacy or cost risk, record it in the ADR's Consequences and link the HLD/SAD
§8 section that assesses it.

## Security, privacy and cost in every HLD and SAD

This section owns the rule `SKILL.md` states in its gates. Every HLD and SAD that is
produced or materially changed carries, in §8:

- a **threat model**: STRIDE mapped to the OWASP Top 10 (current edition and mitigations
  in `threat_modeling.md`); set `security-reviewed: true` when signed off;
- a **FinOps cost-estimate matrix** (provider calculators + Infracost); set
  `cost-reviewed: true` when signed off;
- a **DPIA** where the system processes personal or regulated data (`privacy.md`); set
  `privacy-reviewed: true`, or `n/a` when there is no personal data.

A significant residual security, privacy or build-vs-buy cost risk becomes an ADR.
Wherever the repo allows it, enforce the set as Architecture-as-Code in CI: front-matter
and ADR linting, conformance-checklist validation, diagram rendering, fitness functions
and an Infracost cost gate (`automation.md`).

## Diagrams — C4, rendered from a model where possible

Capture software structure with the **C4 model**, because one notation across levels is
what lets a reader zoom without relearning:

- **L1 Context** and **L2 Container**: always, in the HLD.
- **L3 Component**: for a container that an ADR's `affects:` names or that has 3 or more
  components, in its SD.
- **L4 Code**: only when generated from code.

Embed mermaid in the relevant doc, or keep a single **Structurizr DSL** model
(`diagrams/workspace.dsl`) and render all levels from it. Ready-to-copy L1–L4 snippets,
the mandate table, ArchiMate views for higher altitudes, ER and entity-lifecycle views for
data, BPMN-style process views, and the Structurizr DSL pattern are in `mermaid-guide.md`.
