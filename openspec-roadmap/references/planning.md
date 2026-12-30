# Planning a Skeleton, Triaging Ideas, and Keeping the Roadmap Clean

Read this when the user wants a roadmap for a goal ("I want to build a booking app"), wants to fold new ideas into an existing roadmap, or when you shape or add an idea and need the duplicate/overlap/contradiction checklist.

## Principles

- **A skeleton, not a plan.** The first roadmap is a provisional outline. It will change as ideas arrive and items are shaped. Detail only what is near; keep the rest coarse.
- **Nothing starts by accident.** Skeleton items are `idea` by default. `propose` accepts only `ready` items, so every item still passes through shaping with the user before work starts.
- **The user owns the content.** You structure, question, and propose; the user decides. Never invent domain facts (business rules, regulations, user needs) to fill gaps: ask, or record the gap under `## Open questions`.
- **Write through the script.** Create the skeleton with `roadmap.mjs import` and change dependencies with `roadmap.mjs needs`, so ids, cycles, and references are validated before anything is written.

## Building a skeleton

### 1. Gather input

Ask only what the available material does not already answer:

- The goal in one sentence, and who it is for.
- What "first usable" means: the smallest outcome worth releasing.
- Explicit non-goals for now.
- Constraints: stack, deadline, team size, compliance, integrations.
- New project, or an existing codebase?

If a PRD, requirements document, or architecture document exists, use it as the input and ask only about gaps; do not repeat requirements elicitation. For an existing codebase, read `openspec/specs/` and run `openspec-explore` on unclear areas first, so the skeleton does not propose what already exists.

### 2. Choose a lens

- **Walking skeleton (default).** The thinnest end-to-end slice first, then widen. Good for most products and for technical projects (CLIs, libraries, infrastructure).
- **Risk-first.** Put the biggest unknowns (a new integration, performance, an unproven algorithm) into the first milestone. Combine with the walking skeleton when risk is high.
- **Domain events (Event Storming / Event Modeling style).** For process-heavy domains (booking, ordering, claims, approvals). Ask the user to tell the flow as past-tense events ("Room reserved", "Payment captured"), then map:

  | Event timeline | Roadmap |
  | --- | --- |
  | Pivotal events | Milestone boundaries |
  | Swimlanes / bounded contexts | `track` |
  | One command → event → view slice | One item |
  | Event order and policies ("when X, then Y") | `needs` |
  | Hotspots (disagreement, unknowns) | `## Open questions` or a risk-first item |
  | Given/when/then for a slice | `## Proof` |

  The events must come from the user; you sort, connect, and question them. Save the timeline as `roadmap/_domain.md` (a Mermaid diagram plus short notes): files starting with `_` are not items, so it stays as shared context for later shaping and `openspec-explore`.

Skip the domain-event lens when the domain is thin; forcing it produces invented events.

### 3. Decompose

- Milestones cover the whole goal, each with one observable `outcome` and the items it needs.
- Items for the **first milestone**: a title, a one-line `why`, `needs`, and a `track`/`size` if known. Make an item `ready` only when the user has agreed its `why`, `outcome`, and `proof`; `import` refuses a `ready` item without all three.
- Later milestones: coarse `idea` items, or plain `inbox` lines when even the title is uncertain.
- Every item must be a change someone can implement and verify. Turn "research X" into an open question or a small spike item with a concrete proof ("a written decision in design.md").

### 4. Optional: a panel of agents

Use a panel only when the user asks for it or the goal is large and unfamiliar, and only if you can spawn subagents; otherwise decompose together with the user. Give three subagents the same input and one lens each (walking skeleton, risk-first, domain events). Score the drafts on coverage of the goal, thinness of the first milestone, realistic dependencies, and items that are real changes. Synthesize from the best draft, take the strongest ideas from the others, and present the result to the user as a proposal, noting where the drafts disagreed.

### 5. Critic pass (always)

Before showing the skeleton, check it once:

- Does every milestone have an outcome a user could observe?
- Is the first milestone as thin as it can be?
- Do the riskiest unknowns sit early enough?
- Is any item too big (would clearly be `l`/`xl`, or touches several capabilities)? Split it.
- Is any item not a change (research, meetings, "improve quality")? Rephrase or move it to open questions.
- Are the `needs` real, or just a guessed order? Have a subagent keep only those that pass "What counts as a need" in `ordering.md`, and drop guessed edges: they distort `next`'s ranking.
- Anything that contradicts the stated non-goals or constraints?

### 6. Write it

1. Write the plan as JSON (format below) to a temporary file outside the repository.
2. Run `roadmap.mjs import <plan.json> --dry-run` and fix every reported error. Exit 0 means it is valid; it lists the files it would write.
3. Show the user the skeleton from the plan itself (milestones, titles, needs). A dry run writes nothing, so `status` cannot show it yet.
4. With the user's confirmation, run `roadmap.mjs import <plan.json>`, then `roadmap.mjs check` and `roadmap.mjs status` (or `status --format mermaid` for the dependency graph).

`import` only adds: it refuses ids that already exist, never overwrites files, stamps `proposed_on` on an item whose change is already open (the change's `created` date, else today, as `propose` would have), appends new milestone ids to `config.milestones`, and appends inbox lines. It refuses the whole plan (writing nothing) if any entry is invalid or if the plan would add a `check` finding (unknown need, cycle, invalid id or track, archived-id reuse, and so on). The exception is `active-unmet-needs`: an item for an already open change keeps the needs its change really has, and `import` writes it and lists the finding instead of refusing, since dropping the need to pass would hide it. Give an item for an open change the prerequisites its proposal states.

Done when: `import` succeeded, `check` exits 0, and the user has seen the skeleton.

### Plan format

```json
{
  "milestones": [
    { "id": "bookable-mvp", "title": "A guest can book a room", "outcome": "A guest books and pays for a room end to end.", "needs": ["book-room", "pay-booking"] }
  ],
  "items": [
    { "id": "room-catalogue", "title": "Show available rooms", "state": "ready", "track": "booking", "size": "s",
      "why": "Guests must see rooms before they can book.", "outcome": "- Rooms list with price and availability",
      "proof": "- e2e test lists seeded rooms", "openQuestions": "", "link": "LIN-12" },
    { "id": "book-room", "title": "Book a room", "needs": ["room-catalogue"], "why": "Core flow." },
    { "id": "pay-booking", "title": "Pay for a booking", "needs": ["book-room"] }
  ],
  "inbox": ["Loyalty points for returning guests"]
}
```

- `milestones[]`: `id`, `title`, `outcome`, and non-empty `needs` (all required).
- Ids follow the item id rules (lowercase kebab-case, not `archive`, `readme`, or `inbox`, no `YYYY-MM-DD-` prefix). Text fields must not contain `## ` heading lines, since those would start new sections in the item file.
- `items[]`: `id` and `title` required. `state` is `idea` (default) or `ready`. Optional `track`, `size`, `needs`, `link` (text or list), `why`, `outcome`, `proof`, `openQuestions` (Markdown text). Unknown keys are errors, so a typo like `need` is caught.
- `inbox[]`: one line of text each.
- `needs` may name items in the plan, existing items, or archived change ids.

## Folding in new ideas (triage)

Steps 1, 2 and 5 are for a mid-tier subagent, which returns one line per idea with the proposed outcome and the ids involved; the agent talking to the user does steps 3 and 4 from those lines.

The skeleton is a living outline: new ideas keep arriving through `add`. Triage when the inbox has grown or the user asks "where does this fit?".

1. Read `roadmap.mjs status --json`, `roadmap/inbox.md`, the dropped items with their reasons, and the capability names under `openspec/specs/`.
2. For each inbox line, run the hygiene checklist below, then propose one outcome: merge into an existing item, shape into a new item, attach to a milestone, open a new milestone, keep in the inbox for later, or drop.
3. Attach an item to a milestone only if the milestone's `outcome` cannot be true without it. Otherwise leave it unattached: unattached items rank after milestone work in `next`, so new ideas do not silently grow the current milestone.
4. Present all proposals together; apply only what the user confirms: shape the item (SKILL.md "Shape an item"), `roadmap.mjs import` for several new items at once, `roadmap.mjs needs <id> --add/--remove`, or `roadmap.mjs drop <id> --reason`.
5. Place each new item in both directions ("Placing a new item" in `ordering.md`): also add it to the `needs` of the open `idea` items that need it by the test there. This follows from the confirmed idea and needs no second confirmation. For a `ready` item, leave it to the order check. After three or more new items, run the order check (`SKILL.md`, "Check the order").

Never edit or remove items that are `ready`, `proposed`, or `applying` as part of triage without the user asking for that item specifically. The order check may change the needs of a `ready` item, because its critic judges them.

Done when: every inbox line the user went through is shaped, merged, attached, dropped, or deliberately left, and `check` exits 0.

## Hygiene checklist (add, triage, shape)

When you **add** an idea, search the item titles and the inbox for two or three key words of the idea. If one looks like the same thing, mention it in one line and add the idea unless the user objects. Capture should stay cheap; the full comparison happens at triage and shaping.

When you **triage** or **shape**, compare the idea against everything below and report what you find as advice:

| Compare with | Look for | Propose |
| --- | --- | --- |
| Open items and the inbox | **Duplicate**: the same outcome in other words | Merge into one item; keep the clearer id |
| | **Containment**: one idea is part of another | Fold it in, or split the larger item if it is too big anyway |
| | **Shared piece**: both need the same foundation (for example user roles) | Extract the shared part as its own item and make both `needs` it |
| | **Implementation dependency**: building or proving one calls, reads or extends what the other delivers, though the outcomes do not mention it | Add it to `needs`; a `needs` list copied from a sibling item is a guess until checked this way |
| | **Same area, different goal**: both change the same flow or capability | Keep both and declare the shared name in both items' `touches`; use `needs` only if one passes "What counts as a need" in `ordering.md` |
| Active changes (`proposed`/`applying`) | The idea belongs to work in progress | A follow-up item that `needs` the active one; do not widen the active change |
| Dropped items | The same idea was rejected before | Show the old `reason`; ask whether something changed before reviving it |
| Archived changes and `openspec/specs/` | **Already built** | Point to the spec or archive; usually drop or rephrase as an improvement |
| | **Changes current behavior** | Not wrong in itself; record "changes requirement X in spec Y" under `## Open questions` |
| Other items' `## Outcome` | **Contradiction**: the outcomes work against each other | Ask the user which wins; record the decision in both items or drop one with a reason |

Never merge, drop, or rewrite on your own: these are proposals.

`roadmap.mjs status` also reports, factually, when two **active** changes modify the same spec capability or share a declared `touches` name (`specOverlaps` in `--json`). Sequence such changes or expect conflicting requirements. Spec deltas exist only after `propose`, so before that only `touches` carries the overlap: `next` ranks a ready item that shares a name with an open change after one that does not, and names the overlap.
