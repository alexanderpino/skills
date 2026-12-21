# Gate: design-gate

<!-- studio:begin contract -->
- Decides: Can the design be built as written?
- Owner: `technical-director`
- Run by: `design-review`
- Verdict, exactly one of: APPROVED / NEEDS REVISION / NOT ASSESSED
<!-- studio:end contract -->

## What the owner looks at

The design document under `docs/design/`, its Goal, Pages affected and Acceptance criteria sections, and `web-lead`'s answer per criterion.

## Verdicts

- APPROVED: every acceptance criterion has a page that can build it.
- NEEDS REVISION: at least one criterion cannot be built as written; name it.
- NOT ASSESSED: the document or a section is missing; name the input.
