# skills

A collection of [Agent Skills](https://docs.claude.com/en/docs/agents-and-tools/agent-skills/overview) —
self-contained, load-on-demand expertise packages that any compatible coding
assistant can use. Each skill lives in its own directory as an unpacked,
reviewable tree of plain Markdown — install it straight from the directory, with
no packaging or build step.

## Available skills

| Skill | Area | What it does |
| --- | --- | --- |
| [`engine-architect`](engine-architect/) | Game engine architecture | Principled architectural designer and scope gatekeeper for custom game engines—from modern 2D indie games to 2027 3D AAA renderers and open-world engines. Enforces one-way module DAGs, DOD/SOLID boundaries, fixed-step determinism, feasibility pushback, brownfield auditing, ADRs with exit ramps, and stdlib contract validation (`.engine/`). |
| [`engine-builder`](engine-builder/) | Game engine implementation | Contract-first milestone implementer and verifier for custom game engines (2D indie through 2027 3D AAA). Enforces Red-to-Green vertical slices, architecture escalation back to `engine-architect`, branch-loaded runtime/shader/streaming/C-ABI trap checks, and profile-aware stdlib verification (`verify_milestone.py`). |
| [`physically-based-rendering`](physically-based-rendering/) | Graphics / rendering | Expert knowledge of physically based rendering (PBR) and photorealistic image synthesis across offline path tracing and real-time rasterization. |
| [`book-writer`](book-writer/) | Book Writing | Write full-length fiction and non-fiction books through a reusable author persona, with the full apparatus of a real book (figures, citations, footnotes, TOC, index) and a research/fact-check workflow. |
| [`principal-architect`](principal-architect/) | Architecture & business analysis | Master enterprise/solution/software architecture skill: consult and maintain living architecture docs (PRD/HLD/SD/SAD/AD, ADRs, user stories) as a gate around planning and code changes. Runs each change through an OpenSpec-style consult → propose → apply → verify → archive workflow (`/arch-*` commands), with the state held by a stdlib CLI so work resumes across sessions and triage, conflicts and verification are enforced mechanically. A decided change hands over to OpenSpec or spec-kit (`/arch-handoff`): the ISO 29148 drivers, 25010 quality scenarios, Gherkin acceptance criteria, ADRs and TOGAF principles are rendered into their artifacts, every line traced back, gaps marked rather than invented. Conforms to ISO/IEC/IEEE 42010, 25010, 29148; uses TOGAF 10, ArchiMate 3.2, C4, arc42, with STRIDE/OWASP threat models, FinOps estimates, and Architecture-as-Code CI. Reaches below the container boundary too: kernel and OS structure, isolation from containers to confidential VMs, embedded/RTOS and safety-critical design, network topology and segmentation (incl. post-quantum readiness), cloud landing zones, failure domains and exit, and platform end-of-support planning. |
| [`story-refinery`](story-refinery/) | Backlog refinement | Invoked by the user (`/story-refinery <item> [--wishes …]`) or by a calling skill that passes its wishes and gets `handback.json` back: turn a vague backlog item into an implementation-ready package: multi-repo code evidence with `file:line` citations, locked design decisions, testable acceptance criteria, a condensed human-facing description, a machine-readable agent brief, and subtasks decomposed per a configurable house profile. Tracker-agnostic (Jira, GitHub, GitLab, Linear, Azure DevOps, plain markdown) and language-agnostic (the item's language is detected and the refinement, the ticket and the summary come back in it); a `bundle.json` is the single source of truth and every payload is rendered from it, including a one-screen summary to talk a team through the plan. Designed to be layered: a team-tailoring skill loads alongside it, owning the house rules and the config, under a stated precedence and a set of invariants no tailoring may relax. Built for a stream of stories, not one at a time — including several in one run, where the evidence is shared and the judgement never is: a later story inherits the earlier one's dossier and re-verifies it rather than re-deriving it, the follow-ups a refinement creates are tracked with observable triggers, and work that does not exist yet is cited as such — pointing at the item that creates it, with the prerequisite link the tracker needs to hold the order. Reads the ticket's own labels first — a `production-issue` refines differently from a feature, a `sev1` is not refined at all — then carries the field's own techniques as gates rather than advice: example mapping and 3 C's, criterion codes that are assigned once and never renumbered, questions asked as a frontier — the whole round at once, each with a recommendation, and nothing that depends on an answer from that round, partitions and boundary values, decision tables whose completeness is machine-checked, Cynefin (a complex problem gets a probe, not a plan), impact mapping, premortem risks that need a detection signal, Real Options deferral with an expiry, SPIDR and story mapping, INVEST/SMART — a durable dossier so the investigation survives the handoff to an implementer — negative results with re-checkable searches, a glossary, preflight commands that catch a stale anchor, and one shared context every subtask agent reads — and a final adversarial review in which blind critics, handed sealed packets that withhold the author's reasoning, attack the story and its subtasks before anyone implements them. |
| [`spec-writer`](spec-writer/) | Spec sparring | User-invoked only (`/spec-writer <idea or spec>`): a terse sparring partner that turns a rough idea or an existing BDD or OpenSpec spec into an unambiguous, testable, agent-ready one. Mirrors a concrete Given/When/Then scenario early, asks at most three independent questions per turn, each with a proposal, names contradictions, boundary gaps and terminology drift instead of resolving them silently, keeps scenarios to the external contract, and marks every value the user has not confirmed as proposed. In an OpenSpec project it reads the installed version's own format rules and picks the delta operation archive will accept. |
| [`gaia`](gaia/) | Terrain & water reference | Citation-grounded authority on terrain and water for engine and authoring-tool builders: 37 documents across generation, simulation, rendering and architecture, every claim carrying a source and a provenance tier. See [`gaia/STATE.md`](gaia/STATE.md) for what has and has not been audited. |
| [`openspec-roadmap`](openspec-roadmap/) | Roadmap & planning | Keep a plain-file, git-tracked roadmap on top of OpenSpec and feed items into OpenSpec changes under a work-in-progress cap. `proposed`, `applying` and `done` are derived from OpenSpec, never typed, so the roadmap cannot drift from the repository. Turns a product goal into a provisional skeleton (walking-skeleton, risk-first or domain-event lens, validated by `import --dry-run`), triages new ideas against it for duplicates, overlap and contradictions, ranks the next item by milestone, dependency chain and size with the reasons shown, and gates the roadmap in CI with `check`. Items can `link` to tracker tickets; it complements a tracker and never syncs with one. Zero-dependency Node CLI with a test suite. |

More skills will be added over time — each one is independent, so you can
install only the ones you need.

### Superseded

`game-engine-guru` is **retired** and now lives under [`obsolete/game-engine-guru/`](obsolete/game-engine-guru/).
It is superseded by [`engine-architect`](engine-architect/) (design, pruning, feasibility, `.engine/` contract)
and [`engine-builder`](engine-builder/) (contract-first milestone implementation and verification),
and is kept rather than deleted for provenance, legacy scaffolds, and historical cross-skill citations;
see [`obsolete/README.md`](obsolete/README.md).

`terrain-architect` and `terrain-renderer` are **retired** and now live under
[`obsolete/`](obsolete/). Both are superseded by [`gaia`](gaia/), which was distilled from them and
grades every source with a provenance tier. They are kept rather than deleted because
`obsolete/terrain-architect/reference-impl/` is executable and Gaia ships no code, because they
carry longer derivations, and because Gaia's registers cite paths inside them. See
[`obsolete/README.md`](obsolete/README.md).

## Installing a skill

The quickest way is the [`skills` CLI](https://www.npmjs.com/package/skills),
which installs a skill straight into the agent that's running:

```bash
# Install a skill by pointing at its directory in this repo
npx skills add github:alexanderpino/skills/engine-architect
npx skills add github:alexanderpino/skills/engine-builder
npx skills add github:alexanderpino/skills/physically-based-rendering
npx skills add github:alexanderpino/skills/book-writer
npx skills add github:alexanderpino/skills/principal-architect
npx skills add github:alexanderpino/skills/gaia
npx skills add github:alexanderpino/skills/story-refinery
npx skills add github:alexanderpino/skills/spec-writer
npx skills add github:alexanderpino/skills/openspec-roadmap
```

You can also install from a local checkout:

```bash
git clone https://github.com/alexanderpino/skills.git
npx skills add ./skills/physically-based-rendering
```

Prefer to do it manually? Point your skill loader — or just your assistant — at
the unpacked skill directory:

- **Claude / Agent Skills:** point a skill loader at the unpacked directory
  (e.g. `physically-based-rendering/`), which holds the `SKILL.md` and
  its `references/`.
- **Any assistant:** open the skill's `SKILL.md`. It's a router — read it first
  for the core mental model, then open the reference file it points you to.

The unpacked directory is the source of truth. It's plain Markdown, so any coding
assistant — Claude (Sonnet/Opus), Gemini, Codex, etc. — can read the files
directly.

## Repository layout

```
skills/
├── engine-architect/                  # custom game engine architect (2D indie -> 2027 3D AAA)
│   ├── SKILL.md                       # workflow router, modes, hard invariants, completion criteria
│   ├── references/                    # branch-loaded matrices, invariants, 2D/3D patterns, brownfield/feasibility
│   ├── assets/                        # .engine/profile.json schema + ADR template
│   ├── scripts/                       # stdlib contract validator + host probe + unit tests
│   └── evals/                         # trigger + behavior evals
├── engine-builder/                    # contract-driven custom engine implementer (2D indie -> 2027 3D AAA)
│   ├── SKILL.md                       # milestone workflow router, escalation gate, verification criteria
│   ├── references/                    # branch-loaded loop, gates, core-sim, rendering, streaming/C-ABI traps
│   ├── assets/                        # verification receipt JSON schema
│   ├── scripts/                       # profile-aware layer/shader/hygiene/gate verifier + unit tests
│   └── evals/                         # trigger + behavior evals
├── physically-based-rendering/        # unpacked, reviewable skill
│   ├── SKILL.md                       # router + core mental model
│   └── references/                    # load-on-demand deep dives
├── book-writer/                       # unpacked, reviewable skill
│   ├── SKILL.md                       # router + core mental model
│   ├── references/                    # load-on-demand deep dives
│   └── templates/                     # scaffolding (LaTeX, scripts)
├── principal-architect/                 # unpacked, reviewable skill
│   ├── SKILL.md                       # router + core mental model
│   ├── references/                    # load-on-demand deep dives, incl. workflows/ (consult → propose → apply → verify → archive, bootstrap)
│   ├── scripts/                       # arch.py — change-workflow CLI (state, verify, archive) + its tests
│   ├── assets/                        # templates (PRD/HLD/SD/ADR/change…) + CI tooling
│   └── commands/                      # optional /arch-* wrappers per workflow + /principal-architect router
├── story-refinery/                   # unpacked, reviewable skill
│   ├── SKILL.md                       # router + the refinement phases
│   ├── references/                    # load-on-demand deep dives (intake, evidence, AC, example
│   │                                  #   design, risk & options, decomposition, critique…)
│   ├── scripts/                       # bundle tooling (triage/evidence/intake/criteria/validate/review/summary/batch/emit/ingest/progress)
│   ├── assets/                        # bundle schema, skeleton, worked example, ticket templates
│   └── evals/                         # trigger + behaviour evals
├── spec-writer/                      # unpacked, reviewable skill
│   ├── SKILL.md                       # rules + the five steps + a worked example
│   ├── references/                    # OpenSpec mode: live rules, delta operations, checks
│   ├── agents/openai.yaml             # Codex: explicit $spec-writer only
│   ├── scripts/check_spec.py          # mechanical Gherkin and OpenSpec-delta checks (stdlib)
│   └── evals/                         # behaviour evals + invocation eval, with fixtures
├── openspec-roadmap/                 # unpacked, reviewable skill
│   ├── SKILL.md                       # roadmap format, steps, gotchas
│   ├── references/                    # item format, planning, templates
│   └── scripts/                       # roadmap.mjs (Node) + its tests
├── gaia/                             # unpacked, reviewable skill
│   ├── SKILL.md                       # router + provenance tiers
│   ├── STATE.md                       # what has and has not been audited — not part of the skill
│   ├── references/                    # 37 documents + 6 bibliographies
│   ├── registers/                     # what was measured, what went wrong, which guards hold
│   └── scripts/                       # check.py (the guard), index.py, requote.py
└── obsolete/                         # retired, superseded — kept for provenance
    ├── game-engine-guru/              # superseded by engine-architect/ and engine-builder/
    ├── terrain-architect/             # superseded by gaia/ — keeps the executable reference-impl
    ├── terrain-renderer/              # superseded by gaia/
    ├── gauntlet-loop/                 # retired 2026-12: broken commands; self-run state in self-run/
    ├── mission-control/               # retired 2026-12: a 5k-line package, promises the code did not keep
    ├── fan-out/                       # retired 2026-12: built-in subagents cover it
    ├── reasoning-matrix/              # retired 2026-12: no other skill routed to it
    └── kickoff/                       # retired 2026-12 before release: overlaps spec-writer
```

## Maintaining

Edit the files under a skill's unpacked directory and commit them. That directory
is the source of truth and `npx skills add` installs straight from it, so there's
no packaging or build step to keep in sync.
