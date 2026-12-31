# Build loop reporting

## ADDED Requirements

### Requirement: Measurements per step
The loop SHALL record for every agent call and check: item, kind of step, model and provider where they apply, start, working time, suspended time, free disk space before and after, result, tokens and cost. A value that a tool does not report SHALL be recorded as unknown, not as zero.

#### Scenario: Provider without token counts
- **WHEN** a critic's tool reports no tokens
- **THEN** its tokens are unknown, and totals say how many steps are missing

#### Scenario: Totals
- **WHEN** the person runs `autoloop metrics`
- **THEN** it shows tokens, working time and rounds per item and per kind of step

### Requirement: Status file
The loop SHALL write `status.json` whenever its state changes and at least once a minute while running. It SHALL hold a schema version, the time of writing, and what needs the person, runs now, comes next, is done and is waiting. A reader SHALL never see a half-written file, and a program that keeps the file open SHALL NOT stop the loop.

#### Scenario: Waiting for a usage limit
- **WHEN** the loop waits for a limit to reset
- **THEN** `status.json` says which provider and until when

#### Scenario: Next items
- **WHEN** ten items are open and one is blocked
- **THEN** `status.json` lists the open items in the loop's order, and gives the reason for the blocked one

### Requirement: Dashboard page
The loop SHALL write a local HTML page with the content of `status.json`, with what needs the person first. The page SHALL work from disk without a network connection or a model call.

#### Scenario: Loop has stopped
- **WHEN** the page is opened and the last status is older than three minutes while it says the loop is running
- **THEN** the page says that the loop may have stopped, and since when

#### Scenario: Markup in an item title
- **WHEN** an item's title contains `<script>`
- **THEN** the page shows it as text

### Requirement: Decisions can be traced
The loop SHALL record every approval, review level and level change with its time, the facts and rule behind it, the critics and their scores, and a fingerprint of the config in force.

#### Scenario: Why was this applied
- **WHEN** the person runs `autoloop why <item>`
- **THEN** it shows who or what approved the plan, by which rule, and which critics reviewed the code at which level
