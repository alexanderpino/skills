# Host cooperation (builder side)

Some target repositories already run their own agent process: role agents, path-scoped rules, a config
file, an instruction file with a Definition of Done, a change-proposal directory, a session checkpoint and
commit hooks. `engine-architect` `discover-host` detects these generically and records them in
`.engine/host-conventions.json`. This guide is how the builder works inside that process. It never names
or assumes a particular framework: read the file, follow what it says.

## 1. Every session

1. Read `.engine/host-conventions.json` (absent → defaults: write `auto`, commit `auto`, rollback
   `stash_then_reset`, no change process, no checkpoint, hooks never bypassed).
2. Read every file in `instruction_files` once per session. Note its Definition of Done and any
   "must not" lists; they bind like blueprint invariants.
3. Read `.engine/host-capabilities.json` toolchain facts only through `builder_ctl.py preflight`; a stale
   probe means **invoke `engine-architect`** `probe-host`, not guessing.
4. The file looks wrong (a role file that no longer exists, a rule glob matching nothing, a changed build
   command) → **invoke `engine-architect`** `discover-host`. Never patch `host-conventions.json` yourself.

## 2. Precedence

| Question | Winner |
| --- | --- |
| who may write, when to commit, how changes are approved, where ADRs live, which commands build and test | **host process** |
| what code is acceptable | **stricter wins**: host rules ∪ forbidden patterns (`references/verification-gates.md`) ∪ host Definition of Done ∪ milestone gates |
| how autonomous the builder is | `min(requested mode, host config.automation_mode)` |
| a host rule contradicts a gate (e.g. "no sanitizer builds") | the gate still runs; report the conflict and **invoke `engine-architect`** |

`discover-host` maps `automation_mode` to policy: `collaborative` → `write_policy: ask_all`, commits
`ask`; `guided` → `ask_major`, commits `ask`; `autonomous` → `auto`, `auto`; `unknown` (no mode found) →
`auto`, `auto`. Instruction-file text forbidding unrequested commits forces `commit_policy: ask` whatever
the mode says. The user asking for a more careful mode than the host's tightens it for this session; nothing
loosens it. `builder_ctl.py next` prints the effective `policies`; use those, not your own reading.

## 3. Role delegation and review routing

- `role_bindings` maps blueprint → host role name (or `null`). `next` resolves it per milestone as
  `delegate_roles`.
- Bound role → spawn a subagent **with that role name** (the host's role file defines its tools and model).
  Brief: milestone object from `next`, the blueprint, `module_paths`, every rule file from
  `applicable_rules`, the Definition of Done section, the forbidden-pattern table. Ask for code plus tests;
  the builder runs `python3 scripts/verify.py --milestone <ID>` and owns the evidence and commit decision.
- The role returns code that fails a gate → send it back once with the failing log excerpt; second failure
  → implement the fix yourself or record-fail. The role's output is never exempt from gates.
- `review_roles` (`architecture`, `qa`, `security`, `performance`): route the green diff to each bound
  role whose concern it touches, before `record-pass`. Unbound review role → do the review yourself with
  the stance in `references/verification-gates.md`.
- Roles with domain `content` may appear as `agent_role` providers in `.engine/content-providers.json`;
  they receive Asset Request Briefs like any provider and their output passes `asset_lint` like any other.

## 4. Path rules

Before writing **any** file, list the `rules` entries whose `paths` globs match it and read those rule
files. `next` pre-computes `applicable_rules` for the milestone's module paths; files outside those paths
(CMake, tests, tools) need their own lookup. A rule with no `paths` applies to every file. Rules add
constraints; they never remove a gate or a forbidden pattern.

## 5. Definition of Done

`definition_of_done.file` + `heading` name a section in the host's docs. Append every item in it to the
milestone's acceptance. Before `record-pass`, walk the list item by item; an item you cannot satisfy is a
red gate with that item as the reason. Items that need a human (sign-off, manual playtest) → ask the user
and record the answer in the evidence `notes`.

## 6. Writes and commits

| Policy | Behaviour |
| --- | --- |
| `write_policy: auto` | write inside the milestone's module paths, tests and tools without asking |
| `write_policy: ask_major` | ask once per milestone before: new modules, public header changes, build-system edits, file deletions, anything outside `module_paths` |
| `write_policy: ask_all` | present the planned file list once per milestone, wait for approval, then write only those files; a new file outside the list → ask again |
| `commit_policy: auto` | `builder_ctl.py record-pass` commits after green evidence |
| `commit_policy: ask` | one approval per milestone changeset (files, gates, evidence path), then `record-pass --commit-approved` |
| `rollback_strategy` | applied by `builder_ctl.py record-fail`; never roll back by hand |

Batch approvals: one question per milestone, listing everything it needs approved, rather than one per
file. No answer → wait; do not proceed on silence.

## 7. Session checkpoint

`policies.session_checkpoint` names a host status file. `builder_ctl.py` appends exactly one line per
milestone transition (`start`, `done`, `fail`, `escalated`). Do not add lines by hand, do not rewrite or
trim that file, and do not write other session notes into it: they go to `.engine/progress.md`.

## 8. Hooks

`never_bypass_hooks` is always true. `--no-verify`, `-n` on commit, `core.hooksPath` overrides, disabling a
hook script, or committing with a different tool to dodge a hook are all forbidden. A failing hook is a red
gate: read its output, fix the cause, re-run `record-pass`. A hook that cannot pass on this host (missing
tool) → report it to the user with the exact hook output; do not work around it.

## 9. Scope changes go through the host change process

New milestones, new ADRs, changed budgets and dropped deliverables are not builder decisions.

1. Stop work on the current milestone at a clean point (green or stashed with a named message).
2. **Invoke `engine-architect`** `extend` (or `escalate` after strike 3).
3. `change_process.kind: proposal_dir` → `engine-architect` drafts a proposal under `change_process.path`
   and the change waits for host approval. The builder does not resume the affected milestone until the
   approved change appears in `.engine/milestones.json`.
4. `change_process.kind: none` → `engine-architect` writes the change directly after user confirmation.

## 10. Never touch

The host's agent and rule directories, instruction files, hook scripts, config file and checkpoint
contents written by others. ADRs in the host ADR directory are read-only to the builder; new ones come from
`engine-architect` with the next free number in the host's numbering.
