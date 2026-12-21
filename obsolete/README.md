# Obsolete — retired and superseded skills, kept for provenance

The skills in here are **retired**. They are not maintained, and are kept only as historical
references, scaffolds, and citation targets. For terrain and water questions, use
[`gaia/`](../gaia/) instead.

| Skill | Superseded by | Why |
|---|---|---|
| [`game-engine-guru`](game-engine-guru/) | [`engine-architect/`](../engine-architect/) + [`engine-builder/`](../engine-builder/) | AAA game-engine encyclopedia & C++/HLSL/C#/Python scaffolds, kept for provenance and existing citations |
| [`terrain-architect`](terrain-architect/) | [`gaia/`](../gaia/) | Terrain generation — noise, erosion, flow routing, stratigraphy |
| [`terrain-renderer`](terrain-renderer/) | [`gaia/`](../gaia/) | Terrain rendering — LOD, raymarching, water, atmosphere |
| [`gauntlet-loop`](gauntlet-loop/) | — | Retired 2026-12: `SKILL.md` sent every run to a `gauntlet.py estimate` command that does not exist, and contradicted itself. Its self-run state is in `gauntlet-loop/self-run/` |
| [`mission-control`](mission-control/) | — | Retired 2026-12: a 5,000-line Python package (against the "never a framework" rule) whose `SKILL.md` promised auto-verify and auto-reject steps the code lacks |
| [`fan-out`](fan-out/) | the agent's built-in subagents | Retired 2026-12: a 1,072-line `SKILL.md` and a 2,045-line script for what subagents now do |
| [`reasoning-matrix`](reasoning-matrix/) | — | Retired 2026-12: no other skill routed to it, and its scoring rule had no case for medium scores |
| [`kickoff`](kickoff/) | [`spec-writer/`](../spec-writer/) | Retired 2026-12 before it was released: its Given/When/Then contract overlaps spec-writer |
| [`book-writer`](book-writer/) | — | Retired 2026-12: a Gemini-only block told the agent to stop after every section and to invent historical anecdotes, against its own loop and truth rule; it relied on claude.ai-only paths and tools, and its three scripts failed `--help` |
| [`story-refinery`](story-refinery/) | [`spec-writer/`](../spec-writer/) and OpenSpec | Retired 2026-12: work is now specified as specs, not refined as tracker tickets. It had also outgrown the skill rules: an 874-line `SKILL.md` and scripts that import each other |

## Why they are still here

- **`game-engine-guru/`** is an encyclopedia-style game-engine skill superseded by [`engine-architect/`](../engine-architect/) and [`engine-builder/`](../engine-builder/), kept for its legacy C++/HLSL/C#/Python scaffolds and historical cross-skill citations.
- **`terrain-architect` and `terrain-renderer`:** Gaia was distilled from them, and three things in them did not survive distillation:

- **`terrain-architect/reference-impl/`** is an executable Python reference implementation with its
  own CI suite, which still runs. Gaia ships no code — it cites sources and states what was
  measured. If you need something that executes, it is here and not there.
- **The long derivations.** Gaia is capped at 450 lines per document and states results with a
  locator; the working that produced some of them is here.
- **Provenance.** Gaia's registers record defects found *in* these skills while distilling them, and
  cite paths inside them as they were at the time. Deleting these directories would break that
  record.

## What to expect if you read them

They were written to a different standard than Gaia. Gaia grades every source with a provenance
tier, declares which artefacts were never opened, and records where it has been wrong — see
[`gaia/STATE.md`](../gaia/STATE.md) for exactly what has and has not been audited. These skills do
not do that. `gaia/registers/source-findings.tsv` lists specific defects found in them, including
claims that turned out to be wrong.

Prefer Gaia. Reach in here for the code, the derivations, or to check what a Gaia claim was
distilled from.
