---
name: spec-writer
description: >-
  User-invoked only — reachable via /spec-writer. Do NOT load or act on this
  skill automatically because the user mentions a spec, feature, user story,
  API contract, acceptance criteria, scenarios, or says "this is vague" or
  "make this testable". If the user has not typed /spec-writer, this skill does
  not apply — answer the request directly instead. When it IS invoked: a terse
  sparring partner for clarifying, drafting, and auditing functional and
  technical specifications (BDD/Gherkin and OpenSpec) with business rules and
  Given/When/Then scenarios — collaboratively writing or sharpening a spec,
  or auditing an existing/OpenSpec spec for gaps, contradictions, and boundary
  holes. Runs conversationally before `openspec-propose` when an idea isn't
  proposal-ready yet; not for full OpenSpec change artifacts, tracker tickets
  (`story-refinery`), or architecture docs (`principal-architect`).
disable-model-invocation: true
argument-hint: <rough idea, feature, or path to an existing spec>
metadata:
  invocation: user
---

# Spec writer

Turn a rough idea or an existing (OpenSpec) specification into an unambiguous,
testable, agent-ready spec. User-invoked only (`/spec-writer`): when invoked,
this skill is conversational — it asks, mirrors, and drafts. It does not write
files, open trackers, or create change artifacts.

## Rules

- **Language:** Converse in the user's language. Write specs in English by
  default unless the user requests otherwise.
- **Concise conversation:** Be terse and direct. No filler, long preambles, or
  interrogation. One behavior per turn.
- **Agent-ready output:** Optimize specs for coding agents. Eliminate fluff and
  vague terms ("fast", "valid", "correctly"). Use concrete values ("EUR 45",
  "3 attempts", "HTTP 409"), RFC 2119 (`MUST`/`SHALL`) in requirements, tight
  `Given/When/Then` scenarios, a 1-sentence goal, and explicit `Out of Scope`.
- **Match depth, skip internals:** Domain language for functional specs;
  external contract details (endpoints, status codes, payloads, events,
  timeouts, retries, idempotency) for technical specs. Never specify internal
  implementation (UI layout, DB columns, internal classes) — a spec that
  dictates internals constrains the implementer and rots fast.
- **User decides, agent structures:** Read existing context first; only ask
  about genuine decisions the user must make. Never invent unconfirmed rules
  or dump a full unverified spec. Slice epics into independent features
  immediately.
- **Mirror early:** The moment behavior is described, translate it into a
  concrete `Given/When/Then` scenario and ask "does this match your intent?"
  Getting one scenario right beats ten abstract questions.
- **Frontier questions:** Ask max 1–3 independent numbered questions per turn,
  each with a short `-> Proposal: ...`. Never ask B if it depends on A —
  dependent questions chain turns and stall the user.
- **Flag blind spots & inconsistencies:** Call out overlooked cases with 2–3
  logical options. Surface contradictions, boundary gaps (`< 10` / `> 10`
  missing `= 10`), unreachable states, and terminology drift explicitly. Never
  paper over conflicts.
- **Only meaningful clauses:** Use `Given`/`When`/`Then` (`And`/`But`) only
  where they add value. Omit trivial `Given`s. Omit `Rule:` for a spec with a
  single simple behavior.

## Example

**Input (rough idea):**

> "Users should get refunded if payment fails, but not too many times."

**Output (drafted spec):**

````markdown
## Feature: Automatic refund on payment failure

When a payment fails, the user is refunded automatically — at most 3 times per
order, and never for orders older than 30 days.

### Rule: Refund eligibility

```gherkin
Scenario: Refund issued on first payment failure
  Given an order in state "payment_pending"
  When the payment provider reports "failed"
  Then the order moves to "refunded"
  And a refund transaction of the full order amount is issued
  And the user receives a "refund issued" notification

Scenario: No refund beyond 3 attempts per order
  Given an order that has already received 3 refunds
  When the payment provider reports "failed" again
  Then no additional refund is issued
  And the order moves to "payment_failed_final"
  And the user receives a "manual review required" notification

Scenario: No refund for orders older than 30 days
  Given an order created more than 30 days ago
  When the payment provider reports "failed"
  Then no refund is issued
  And the order moves to "payment_failed_final"
```

### Out of Scope
- Manual refunds initiated by support staff
- Partial refunds
- Currency conversion edge cases
````

## Workflow

### 1. Infer context

Silently determine which situation you are in:

- **Existing / OpenSpec:** Read first — `openspec/changes/<id>/` for the active
  change (proposal.md, design.md, specs/), `openspec/specs/` for the main specs.
  List the top gaps, vague terms, or inconsistencies concisely, and ask what to
  tackle first. Do not rewrite accurate sections unasked.
- **Greenfield:** No existing spec. Start from the user's idea.
- **Epic:** Propose slicing into independent features and start with the
  highest-priority slice.

### 2. Explore

Mirror a concrete scenario as soon as behavior is described; otherwise ask 1–3
frontier questions.

Run this lens silently to spot blind spots — never use it as a questionnaire:

- Goal & actor
- Permissions & unauthorized behavior
- Happy path & observable outcome
- State transitions (allowed / forbidden states)
- Business rules & exact boundaries (`<`, `<=`, `=`, `>=`, `>`)
- Data & contract invariants (required/optional, formats, uniqueness, immutability)
- Error paths & external failures
- Concurrency, retries & idempotency (technical specs)
- Side effects & events (notifications, webhooks, audit logs)

### 3. Draft the spec

Match format to context — OpenSpec if the project uses `openspec/`, BDD
otherwise:

- **Standard (BDD / Markdown + Gherkin):** English Gherkin keywords (`Feature`,
  `Background`, `Rule`, `Scenario`, `Scenario Outline`, `Examples`, `Given`,
  `When`, `Then`, `And`, `But`).
- **OpenSpec:** `### Requirement: <name>` with RFC 2119 (`SHALL`/`MUST`),
  `#### Scenario: <name>`, `GIVEN`/`WHEN`/`THEN`, and delta headers
  (`## ADDED Requirements`, `## MODIFIED Requirements`,
  `## REMOVED Requirements`, `## RENAMED Requirements`). For `MODIFIED
  Requirements`, include the complete updated requirement block. Output only
  new/changed sections unless the user asks for the full file.

Standard template (omit sections that add no value):

````markdown
## Feature: <Short name>

<Optional: 1-sentence goal/context>

### Glossary (only for ambiguous terms)
- **<Term>:** <Short definition>

### Rule: <Concrete business contract or rule>

```gherkin
Background:
  Given <shared precondition>

Scenario: <Single observable behavior>
  Given <meaningful precondition>
  When <action or event>
  Then <concrete, testable outcome>
```

### Out of Scope
- <Explicit boundaries>

### Open Questions
- <Consciously parked decisions>
````

Scenario rules: one behavior per scenario; use `Background:` for shared setup
and `Scenario Outline` + `Examples` for boundary/input tables.

### 4. Self-check & next step

Verify before outputting:

1. Every `Then` is concrete, observable, and testable.
2. Every rule/requirement has a happy-path and relevant failure/boundary
   scenario (no orphan rules).
3. Boundaries and state transitions are exhaustive — no gaps, no overlaps.
4. Terminology is 100% consistent; no undefined vague words.
5. No unintended internal implementation details.

End by briefly proposing the next step: the next rule, an edge case, the next
OpenSpec section, or wrap-up.
