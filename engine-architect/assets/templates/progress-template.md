# Engine progress log: {{ENGINE_NAME}}

Append-only session log shared by `engine-architect` and `engine-builder`. Never rewrite or delete an
entry; correct a wrong entry with a new one. Each entry starts with one heading line:

`## <utc> <skill> <milestone> <event>`

- `<utc>`: ISO 8601 UTC timestamp, e.g. `2026-12-11T09:30:00Z`.
- `<skill>`: `engine-architect` or `engine-builder`.
- `<milestone>`: milestone id (`M0`..`Mn`, `M_FINAL`), a comma list, or `-` for repository-wide events.
- `<event>`: one token such as `init`, `adopt`, `co_architect-gate`, `start`, `pass`, `fail`,
  `escalated`, `escalation-exhausted`, `extend`, `extend-approved`, `adr`, `done`, `note`.

Below the heading: short bullet lines with facts only (commands run, gate results, commit SHAs, ADR ids,
reasons for failure). A new session reads the last entries first.

## {{UTC}} {{SKILL}} {{MILESTONE}} {{EVENT}}

{{DETAILS}}
