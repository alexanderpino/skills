# {{ADR_ID}}: {{TITLE}}

> Engine ADR: Nygard format plus the engine sections below. Written by `scripts/architect_ctl.py`
> (`init`, `adopt`, `new-adr`, `extend`, `escalate`) into the host ADR directory with the next free
> number. Append-only: a decision changes only through a new ADR that supersedes this one, and the
> single permitted edit of this file is its Status line becoming `Superseded by ADR-NNNN`.

## Status

{{STATUS}}

## Date

{{DATE}}

## Supersedes

{{SUPERSEDES}}

## Context

{{CONTEXT}}

## Decision

{{DECISION}}

## Consequences

### Positive

{{CONSEQUENCES_POSITIVE}}

### Negative

{{CONSEQUENCES_NEGATIVE}}

### Neutral

{{CONSEQUENCES_NEUTRAL}}

## Fallback ladder

Mandatory. Rung 0 is the default; `architect_ctl.py escalate` steps one rung down after three failed
attempts of a milestone and writes a superseding ADR. An exhausted ladder blocks the milestone and hands
the decision to the human (`co_architect` mode).

{{FALLBACK_LADDER}}

## Performance Impact

Budgets are targets until `scripts/verify.py` measures them; the frame budget is `1000 / target_fps`.
Never fill the Measured column by hand: copy it from `.engine/evidence/<milestone>.json` or `build/perf.json`.

| Metric | Budget | Measured | Gate | Capture |
| --- | --- | --- | --- | --- |
{{PERFORMANCE_ROWS}}

## Platform Compatibility

Every target platform from `.engine/profile.json`. A platform marked `no` needs a migration ADR or a
dated follow-up.

| Platform | Supported | Notes |
| --- | --- | --- |
{{PLATFORM_ROWS}}

## Verification

{{VERIFICATION}}

## Alternatives Considered

At least one rejected alternative with the reason (performance characteristic, risk, migration cost).

{{ALTERNATIVES}}
