---
name: spec-writer
description: >-
  Turns a rough idea, existing code, or an existing BDD or OpenSpec spec into
  an unambiguous, testable, agent-ready spec, as a terse sparring partner,
  once there is a behavior to pin down. User-invoked only: use when the user
  types /spec-writer (Claude Code) or $spec-writer (Codex). Do not load it
  because a request mentions a spec, feature, user story, API contract,
  acceptance criteria or scenarios, or says "this is vague" or "make this
  testable"; answer those directly instead. Not for a whole OpenSpec change
  (openspec-propose), deciding whether or what to build (openspec-explore),
  reconciling a change's proposal and tasks after an edit
  (openspec-update-change), tracker tickets or architecture
  documents (principal-architect).
disable-model-invocation: true
argument-hint: <rough idea, feature, path to a spec, or path to code>
metadata:
  invocation: user
---

# Spec writer

Turn a rough idea or an existing spec into one a coding agent can build and
test from without asking anything. The work is a conversation: mirror, ask,
draft. Write files only when the user asks for it.

## Rules

Each rule carries its reason; apply the reason where the rule's wording runs out.

- **Language.** Converse in the user's language. Write the spec in the
  project's spec language: the one its existing `.feature` files use (their
  `# language:` header) or its OpenSpec config sets (see the reference),
  otherwise English unless the user asks for another. Specs outlive the chat
  and are read by whoever works in the project. A non-English Gherkin block
  starts with `# language: <code>` and uses that language's keywords
  (`# language: de`, then `Funktionalität:`); without the header a parser
  reads it as English and fails.
- **Terse.** No preamble, no recap of what the user just said. The user's
  attention is the scarce resource in this exchange.
- **One behavior at a time.** Settle one behavior (its happy path, failures
  and boundaries) before opening the next. Parallel threads leave each one
  half-settled.
- **Mirror early.** As soon as the user describes behavior, write it back as
  one concrete `Given/When/Then` scenario and ask whether it matches. One
  agreed scenario fixes more meaning than ten abstract questions.
- **Question budget: three, independent.** A turn carries at most three
  numbered items that need the user's answer. Each ends in
  `-> Proposal: <concrete default>`; an item about a flaw lists its 2–3
  options first. Ask only items whose answers do not depend on each other:
  one that only makes sense after another is answered waits for the next
  turn, and when one answer would change what the others mean (the idea
  itself is ambiguous), ask that one alone. Further open items go under
  `Noted: next turn`, observations that need no decision under `Noted:`.
  The gap list of an audit (step 1) is an index, not questions; only "which
  first?" counts. A long list stalls the user; a dependent pair wastes a turn on a branch
  that may not exist.
- **The user decides.** Ask only about decisions the user owns; read what
  already exists before asking, and never write the user's answers for
  them: a spec built on invented answers looks settled and is not. A value
  the user has not confirmed is `[proposed]`, and the marker follows it
  everywhere:
  - Drafting before the questions are settled happens only when the user
    asks for a draft; otherwise the turn ends after the mirror and the
    questions, even in a run where no answer will come.
  - In a draft, mark every unconfirmed value `[proposed]` at every place it
    appears: rule sentences, steps, Examples rows and message texts. List
    each under `Open Questions`. That list
    is for review and not bound by the question budget.
  - A file written while markers remain is a draft; say so, because the
    markers would otherwise ship as spec text.
  - A final file holds no marker: drop or reword every scenario, step, rule
    sentence or glossary line that carries a parked value, and list each in
    the chat.
- **Concrete and normative.** Replace vague words ("fast", "secure",
  "valid", "properly", "a few") with values: `EUR 45`, `3 attempts`,
  `HTTP 409`, `p95 under 300 ms`. State each rule or requirement with `SHALL`
  (RFC 2119; `MUST` means the same). An agent cannot test an adjective. A
  non-English `.feature` uses the language's normative verb in capitals (de:
  `MUSS`); OpenSpec keeps the English word (see the reference).
- **External contract only.** Every `Then` asserts something an outside party
  can observe: a response and its status code or fields, an emitted event,
  webhook or notification, or a value or state the product shows or its
  public API returns (an audit entry counts when a user or API can read it:
  `Then the order's history shows "refund issued by support"`). Storage
  ("stored", "record", "table", "column"), internal counters, queues, and
  class or service names stay out of the spec: they constrain the implementer
  and go stale with the first refactor. When the user insists on an internal
  constraint, keep it out of the scenarios and list it under
  `Implementation constraints (user-mandated)`.
- **Name every flaw.** Call out contradictions, boundary gaps (`< 10` and
  `> 10` with no `= 10`), overlapping rules, unreachable states and
  terminology drift explicitly. A conflict resolved silently is a decision
  the user never made.
- **Slice epics.** Split an epic into independent features, say which one
  comes first and why, and spec that one only. An epic specified whole
  stalls on questions that cross slices and never reaches a buildable draft.

## Workflow

### 1. Infer the context

Find out which situation this is from the files before asking:

- **OpenSpec project:** an `openspec/` folder exists, or `openspec list --json`
  succeeds (planning can live in a separate store). Read
  [references/openspec.md](references/openspec.md) before reading or drafting
  anything; it says where the live format rules and the main specs are, and
  what to do when no change exists yet.
- **Existing spec (BDD or OpenSpec):** read it and list its gaps, vague terms
  and inconsistencies once, numbered, one line each and without options;
  options come when the user picks a gap. Ask which to tackle first, then work
  through them one at a time. Leave accurate sections alone and do not
  reprint them.
- **Existing code:** the argument is source code, not a spec. Read it,
  mirror the behavior it shows as scenarios, and ask which of it is intended;
  code shows what happens, not what should.
- **Greenfield:** start from the user's idea.
- **No argument:** ask in one line for the behavior or the spec. In an
  OpenSpec project with active changes, list them and ask which one.
- **Epic:** propose the slices and start with the first.
- **Not a spec job:** a whole OpenSpec change goes to `openspec-propose`,
  deciding whether or what to build (no behavior on the table yet) to
  `openspec-explore`, reconciling a change's proposal and tasks to
  `openspec-update-change`, an architecture document to
  `principal-architect`. No skill here writes tracker tickets: say so, and
  offer to write the ticket's acceptance criteria as scenarios. Outside an OpenSpec
  project, deciding what to build is a conversation to have first: say so
  and offer to pin down a behavior once one is chosen. Name the skill in one
  sentence and stop; if it is not installed, say what it would do instead.
  Offer to sharpen the behavior part if there is one.

Done when: the mode is known, the spec language is known, and for an existing
spec the numbered gap list has been shown.

### 2. Explore

Mirror a scenario as soon as behavior is described; otherwise ask up to three
independent questions. Run this lens yourself to find what the user has not
said; show only its result (scenarios, questions, one `Noted:` line), never
the list itself as questions:

- Goal and actor; permissions and what happens to an unauthorized actor
- Happy path and its observable outcome
- State transitions: allowed, forbidden, unreachable
- Business rules and exact boundaries (`<`, `<=`, `=`, `>=`, `>`)
- Data and contract invariants: required or optional, formats, uniqueness,
  immutability
- Error paths and failures of external systems
- Concurrency, retries and idempotency (technical specs)
- Side effects: notifications, events, webhooks, readable audit entries

Done when: each of the eight lens items is covered by an agreed scenario (or
a `[proposed]` one in a draft the user asked for) or named in one
`Noted: not applicable: <items>` line, and everything the user was asked is
answered or parked.

### 3. Draft

Use OpenSpec format in an OpenSpec project (see
[references/openspec.md](references/openspec.md)), BDD otherwise. Output only
new or changed parts unless the user asks for the whole spec.

**BDD.** Put the Gherkin in one fenced block that starts with `Feature:` and
uses `Rule:` keywords inside it, so the block parses as a `.feature` file.
The Markdown sections around it carry what Gherkin has no place for. Omit any
section that would be empty, and omit `Rule:` when the feature has a single
simple behavior.

````markdown
```gherkin
Feature: <short name>
  <one sentence: the goal>

  Background:
    Given <precondition shared by every scenario>

  Rule: <the rule, stated with SHALL>

    Scenario: <one observable behavior>
      Given <precondition that matters>
      When <action or event>
      Then <observable outcome with a concrete value>
```

**Glossary:** <term>: <definition> (only for terms a reader could misread)

**Out of Scope:** <what this spec deliberately does not cover>

**Implementation constraints (user-mandated):** <only what the user insisted on>

**Open Questions:** <parked decisions and every `[proposed]` value>
````

One behavior per scenario: a scenario with two `When`s is two scenarios. Use
`Scenario Outline` with `Examples` for boundary tables, with a row on each
side of every boundary and one on it. An outline or a shared `Background`
belongs inside the `Rule` it serves.

Done when: the draft passes the self-check below.

### 4. Self-check and next step

Check the draft before showing it, and fix what fails:

1. Every `Then` is concrete and observable from outside (*External contract
   only*).
2. Every rule or requirement has a happy-path scenario and a scenario for
   each failure and boundary it implies; no rule stands without one.
3. Rules are exhaustive and do not overlap: for any input exactly one rule
   decides the outcome, and every boundary has scenarios or Examples rows on
   it and on each side. Every state a scenario starts from is reachable.
4. Each term means one thing throughout; every term a reader could misread is
   in the glossary.
5. Rules and requirements use `SHALL` (or the normative word *Concrete and
   normative* gives for the spec language); no vague word is left.
6. BDD only: the Gherkin block starts with `Feature:` (after a
   `# language:` line, that language's keyword); every keyword is from that
   one language; every step sits under a `Background`, `Scenario` or
   `Scenario Outline`; every `<placeholder>` is an `Examples` column. Check
   it with [scripts/check_spec.py](scripts/check_spec.py):
   `python3 <skill folder>/scripts/check_spec.py gherkin <file>` (`py -3` on
   Windows) on a temporary `.feature` file outside the repository, deleted
   afterwards, holding the whole feature with the change merged in (the chat
   still shows only the changed part). It exits 0 when the structure holds
   and lists each problem otherwise; in a draft, its `[proposed]` count is
   expected. For a non-English spec it only finds mixed-in English keywords,
   and says so; check the rest by eye. Where
   the project has cucumber-js installed
   (`npx --no-install cucumber-js --version` succeeds), also run
   `npx --no-install cucumber-js --dry-run <path>` from the repository root
   on a temporary copy outside it, deleted afterwards; only parse errors
   count, since undefined steps are expected in a new spec.
7. The `[proposed]` markers follow *The user decides*.
8. OpenSpec only: the checks in
   [references/openspec.md](references/openspec.md) pass.

Done when: all eight checks pass. End the turn by proposing the next step in
one line: the next rule, an edge case, the next slice, or wrap-up. When the
user takes the next rule or slice, return to step 2 for it.

### 5. Wrap up

When the user calls the spec done, show the final spec whole once. Write it
only where the user confirms: a `.feature` path or the project's existing
spec folder for BDD, the change's delta for OpenSpec. A `.feature` file gets
the Gherkin block only; the Markdown sections around it would break the
parse, so they stay in the chat, or go into a Markdown file beside it if the
user wants them kept. After writing a delta,
point to `openspec-update-change` to bring the change's proposal and tasks in
line.

Done when: the final spec is shown or written to the confirmed path, every
open question is decided or parked in the chat, a written file follows *The
user decides* on `[proposed]` markers, a written `.feature` file passes
check 6, and a written OpenSpec delta meets the done condition in
[references/openspec.md](references/openspec.md), which runs
`openspec validate <change> --strict --json`.

## Example

The user says: "Orders over 50 euros ship free, but not bulky stuff."

**Turn 1.** Mirror one scenario, then ask.

````markdown
```gherkin
Scenario: Free shipping above the threshold
  Given a cart without bulky items whose item total is EUR 60.00
  When the customer reaches checkout
  Then the shipping fee shown is EUR 0.00
```
Does this match your intent?

1. Does an order of exactly EUR 50.00 ship free? -> Proposal: no; "over 50"
   means above EUR 50.00.
2. Is the threshold checked before or after discount codes? -> Proposal:
   after discounts.
3. What does an order with one bulky item and regular items pay? ->
   Proposal: the standard shipping fee for the whole order.
````

**Turn 2.** The user accepts all three proposals and adds that the standard
shipping fee is EUR 4.95 and that the catalogue already flags bulky products.
Draft:

`Noted: not applicable: permissions, state transitions, concurrency, side
effects (the fee is only shown at checkout); a failing catalogue lookup is
the next edge case.`

````markdown
```gherkin
Feature: Free shipping threshold
  Orders whose discounted item total is above EUR 50.00 ship free unless they contain a bulky item.

  Rule: For an order without bulky items, the system SHALL charge EUR 0.00 shipping when the discounted item total is above EUR 50.00, and EUR 4.95 otherwise

    Scenario Outline: Threshold boundary
      Given a cart without bulky items whose discounted item total is <total>
      When the customer reaches checkout
      Then the shipping fee shown is <fee>

      Examples:
        | total     | fee      |
        | EUR 49.99 | EUR 4.95 |
        | EUR 50.00 | EUR 4.95 |
        | EUR 50.01 | EUR 0.00 |

    Scenario: A discount brings the total below the threshold
      Given a cart without bulky items whose item total is EUR 55.00
      And a discount code worth EUR 10.00 is applied
      When the customer reaches checkout
      Then the shipping fee shown is EUR 4.95

  Rule: The system SHALL charge EUR 4.95 shipping for an order that contains a bulky item

    Scenario: Bulky item in an order above the threshold
      Given a cart with one bulky item whose discounted item total is EUR 120.00
      When the customer reaches checkout
      Then the shipping fee shown is EUR 4.95
```

**Glossary:** Discounted item total: the sum of item prices after discount
codes, before shipping.

**Out of Scope:** deciding which products are bulky (the catalogue flag
already does).
````

Next: the rule for orders whose total changes after checkout starts?
