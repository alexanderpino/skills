---
name: design-review
description: "Reviews a design document and runs the design gate."
disable-model-invocation: true
---
# Design review

<!-- studio:begin contract -->
- Kind: review, phase `design`
- Agents: `web-lead`
- Gates: `design-gate`
- Reads: `design-doc`
- Verdict, exactly one of: APPROVED / NEEDS REVISION / NOT ASSESSED
<!-- studio:end contract -->

## Steps

1. Read the design document named by the user. If it is missing, the verdict is NOT ASSESSED, naming the file.
2. Start `web-lead` with the document's path; it says whether each acceptance criterion can be built in `src/`.
3. Run the `design-gate` with that evidence: APPROVED when every criterion can be built, NEEDS REVISION when one cannot, NOT ASSESSED when a section could not be read.

## Output

The verdict, one of APPROVED, NEEDS REVISION or NOT ASSESSED, and the evidence for it.
