# ADR-NNNN: <Decision Title>

- **Status:** accepted | proposed | superseded
- **Date:** YYYY-MM-DD
- **Scope:** <capability or module(s) affected>

## Context

<Technical constraint, platform/team requirement, or host toolchain fact driving this decision.>

## Decision

<Concrete architectural choice (language, GAPI, memory/streaming layout, physics/networking seam, or accepted feasibility risk).>

## Alternatives Considered

- **<Alternative A>:** <why rejected or deferred>
- **<Alternative B>:** <why rejected or deferred>

## Invariant & Budget Impact

- **Layering / DAG:** <confirm strict one-way dependencies across layers 0..6>
- **Hot-path / Determinism:** <confirm zero per-frame allocations and step determinism impact>
- **Budgets:** <delta on frame_time_ms, ram_mb, vram_mb, or streaming_io_mb_s>

## Exit Ramp

- **Trigger to reverse:** <observable metric, team shift, or platform blocker that invalidates this choice>
- **Bounded migration path:** <how to swap or unwind behind the existing seam without rewriting layers 2..4>
