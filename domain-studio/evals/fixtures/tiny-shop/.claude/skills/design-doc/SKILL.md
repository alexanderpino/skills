---
name: design-doc
description: "Writes a design document section by section."
disable-model-invocation: true
---
# Design doc

<!-- studio:begin contract -->
- Kind: authoring, phase `design`
- Agents: `technical-director`
- Writes: `design-doc`
<!-- studio:end contract -->

## Steps

1. Ask `technical-director` for the goal and the pages affected. Done when both are written down.
2. Copy `.claude/docs/templates/design-doc.md` to `docs/design/<name>.md` and fill each section with `technical-director`. Done when no section is empty.
3. Show the user the document and ask to write it. If the user does not answer, report NOT ASSESSED for the approval.

## Output

The path of the design document, and which sections the user still has to approve.
