# Researching the domain's knowledge

Roles say who does the work; this step finds what they know. Everything a
studio states about the domain has a `basis`, the same as a role does:
`user`, `repo`, `source:<url or path>`, or `model` when nothing confirms it.
`coverage` lists every `model` basis, and the hand-over repeats the list.

## What to research

| For | Find | Lands in |
|---|---|---|
| Each kind of product, technique or case the domain keeps meeting (a genre, a market, a material, a platform class) | The defaults professionals choose, why, and when they break them | `[[pack]]`, grouped in a `set` |
| Each place with its own laws | The standards, budgets and classic mistakes for that kind of work | `[[rule]]` |
| Each artefact with sections | The profession's own template or standard for it | `[[artefact]]` |
| Practice that spans roles (how the field tests, releases, reviews, measures) | Published methods, post-mortems, handbooks | `[[doc]]` |
| Each fact a workflow needs from the repository (test results, counts, states) | What the toolchain can report, and its output format | `[[script]]` |
| Each tool, API or standard with versions | The pinned version's own documentation | `docs/reference/<tool>/`, and an `[[assumption]]` until it is saved |

## Finding the pack sets

Ask of the domain: which cases recur, where a professional says "for this kind,
you normally do X"? Each answer is a set, and its cases are the packs. A set is
worth having when the same workflow would otherwise ask the same questions for
every case. Name the set and the cases with the field's own words.

List the cases from the field's own classifications (catalogues, award
categories, standards, store taxonomies, textbooks' chapter lists), then ask the
user which the studio must cover. Research the chosen ones; record the rest as a
line in the hand-over.

## How to research

1. Search per item, not per domain: the case or topic by name, plus "best practices", "post-mortem", "guidelines", "standard", "pitfalls".
2. Prefer, in order: the field's standards and official documentation; practitioners writing about shipped work; textbooks and courses; aggregated advice.
3. Save each source used as `docs/reference/<set or topic>/<source>.md`: URL, date retrieved, and the statements taken from it, as stated.
4. A statement is sourced when two sources from different publishers, neither citing the other, support it, or when one source of the first kind in step 2 (a standard or official documentation) does. Anything else is written with its basis as `model`.
5. With no search or fetch tool, ask the user for documents or links, and say at hand-over how much rests on `model`.

Research runs well in parallel: one agent per pack set or per department, each
given the items, the source order above, the folder to save into, and the
instruction to return the saved file paths with the basis per item. Read what
comes back before using it.

The step is done when every `[[pack]]`, `[[rule]]`, `[[doc]]` and sectioned
`[[artefact]]` in the spec has a `basis`, each `source:` path exists, and the
user has seen the count of items resting on `model`.
