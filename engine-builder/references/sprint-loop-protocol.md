# Sprint loop protocol

One sprint = one milestone, from `next` to a recorded pass or a recorded fail. The plan in `.engine/` is
fixed input: execute it, never redesign it. `builder_ctl.py` below means `python3 scripts/builder_ctl.py`
from this skill, always with `--root <repo>`. Exit codes: 0 ok, 1 check failed, 2 usage or contract
error, 3 escalate.

## 1. Session start (every session, before any code)

1. `.engine/profile.json` missing → stop and **invoke `engine-architect`**. Do not scaffold anything.
2. Read, in this order: `.engine/profile.json`, `.engine/milestones.json`, `.engine/host-conventions.json`
   (when present), the last 40 lines of `.engine/progress.md`, `git log --oneline -15`, `git status`.
3. `builder_ctl.py preflight --root <repo>`. It checks the contract against `assets/schemas/`, the host
   probe age (< 24 h) and a clean tree outside `.engine/`. Fix every failure before writing code:

| Preflight failure | Action |
| --- | --- |
| contract invalid | `builder_ctl.py validate`; a schema error in a file the builder does not own → **invoke `engine-architect`** |
| host probe stale or missing | **invoke `engine-architect`** `probe-host`; never guess toolchain versions |
| dirty tree | finish or stash the previous work with the user's knowledge; never `reset` someone else's edits |
| milestone `in_progress` from a crashed session | resume it: re-read its evidence and `progress.md` lines, keep `base_commit` |

4. Host conventions present → apply `references/host-cooperation.md` before step 2 of the loop.
5. Brown-field profile (`origin: brownfield`) → also apply `references/brownfield-execution.md`.

## 2. The loop (exactly one milestone)

| Step | Command / action | Output that matters |
| --- | --- | --- |
| 1 select | `builder_ctl.py next --root <repo>` | milestone id, goal, deliverables, gates, blueprints, module_paths, capabilities, delegate_roles, review_roles, applicable_rules, definition_of_done, policies |
| 2 start | `builder_ctl.py start --root <repo> --milestone <ID>` | status `in_progress`, `base_commit = HEAD` |
| 3 load | read **only** the blueprints `next` listed (`references/blueprints/<name>.md`) | invariants, file layout, test list |
| 4 content | `required_capabilities` non-empty → `builder_ctl.py brief --root <repo> --milestone <ID> --role <role> --target-path assets/raw/<file> --format <fmt>` per asset | `.engine/briefs/AB-*.json` for the bound provider |
| 5 build | delegate or implement (section 3); tests first (section 4) | code + tests under the milestone's module paths |
| 6 verify | `python3 scripts/verify.py --milestone <ID>` | exit 0 and `.engine/evidence/<ID>.json` |
| 7 record | pass → `record-pass`; approach wrong → `record-fail` (section 5) | status, commit or stash |
| 8 hygiene | summarise, drop blueprint text (section 6) | 3 lines in `progress.md` |

`next` returning `all_done: true` → stop and report; Day-2 work is **invoke `engine-architect`** `extend`.
`next` returning blocked milestones → report the `message` verbatim and stop; do not pick a milestone by hand.

## 3. Delegation

- `delegate_roles[<blueprint>]` names a host role → spawn a subagent **of that role name** with this brief:
  the milestone object from `next`, the blueprint file, the module paths, every rule file in
  `applicable_rules`, the Definition of Done section, and the forbidden-pattern table from
  `references/verification-gates.md`. The role writes code; the builder keeps verification, evidence and
  the commit decision.
- Role is `null` → implement directly.
- Review: after green gates and before `record-pass`, route the diff to `review_roles.architecture` (new
  public interfaces), `qa` (test changes), `security` (parsers, network, file IO), `performance` (any path
  under a `perf` gate). A review finding is a red gate: fix, re-run verify.
- Content: hand each brief to the provider bound in `.engine/content-providers.json`. Everything it writes
  under `assets/raw/` must pass `python3 tools/validators/asset_lint.py assets/raw build/procedural --briefs
  .engine/briefs --json` (the brief's `lint_cmd` lints its one `target_path` the same way; budgets, colour spaces
  and normal convention come from the brief). A brief's `target_path` uses a linted suffix (`builder_ctl.py
  validate` rejects others); a PNG export may add only its `<target>.meta.json` sidecar.
  Three rejected re-export rounds → the milestone's `procedural_fallback`, logged with
  `builder_ctl.py log`. Template: `assets/templates/asset-request-brief.example.json`.

## 4. Tests before code

For every new public function or system:

1. Unit test of the contract (pre/post-conditions from the blueprint).
2. Degenerate inputs: zero, empty, null handle, NaN, +-Inf, `INT_MAX`, negative, exact boundary, capacity
   plus one. Label them `degenerate` in CTest so the `unit` gate runs them.
3. Threaded code: a `threading`-labelled test that the `tsan` gate runs.
4. The integration, replay, visual or perf harness the milestone's gates name.

Write the failing test, watch it fail for the right reason, then write the code. A test that never failed
has not proven anything.

## 5. Bounded retry

- **Iteration** (free): compile error, failing test, red gate → read the log, fix, re-run verify. Keep going
  while each run gets closer (fewer failures, a different failure).
- **Attempt** (counted): the approach is wrong — the design cannot meet a gate, the same gate fails three
  verify runs in a row with no new information, or the fix would need a decision outside the blueprint.
  Record it: `builder_ctl.py record-fail --root <repo> --milestone <ID> --reason "<gate>: <evidence>"`.
  It stashes the attempt (`git stash push --include-untracked -m "engine-builder <ID> attempt n"`), resets to
  `base_commit` (or follows the host `rollback_strategy`) and counts the strike. Recover ideas from the stash;
  never pop it blindly.
- Next attempt must change the approach and say how in its first `progress.md` line.
- Strike 3 exits 3 and marks the milestone `escalated` with `.engine/escalations/<ID>.json` → stop coding
  and **invoke `engine-architect`** `escalate`. It moves one rung down the fallback ladder or blocks the
  milestone for a human. Never continue after exit 3.
- Never count as progress: weakening an assertion, deleting or skipping a test, raising a threshold,
  blessing a golden, adding a sanitizer suppression, adding a warning pragma, or editing `verify.py`.
  Any of these is a failed attempt dressed as a pass. `verify.py` is regenerated by `engine-architect
  gen-verify`; a gate it lacks or gets wrong is an escalation, never a local edit.

## 6. Recording a pass

1. `python3 scripts/verify.py --milestone <ID>` exit 0 on the exact tree being committed.
2. Re-read the Definition of Done section; every item is satisfied or the milestone is not done.
3. `commit_policy: auto` → `builder_ctl.py record-pass --root <repo> --milestone <ID> --message "<summary>"`.
4. `commit_policy: ask` → show the user one changeset summary (files, gates, evidence path), ask once, then
   run `builder_ctl.py record-pass --root <repo> --milestone <ID> --commit-approved`. Without approval `record-pass` exits 1 with
   "commit approval required": wait, do not work around it.
5. Commit hooks fail → fix the cause and re-run; never `--no-verify`, never `git commit` by hand to skip
   evidence checks.

## 7. Context hygiene

- End of sprint: `builder_ctl.py log --root <repo> --milestone <ID> --message "<3 lines>"`: what was built,
  which gate was hardest and why, what the next milestone must know (an interface, a known limit).
- Drop blueprint text from working memory before the next `next`. Carry forward only the `progress.md`
  lines, ADR ids and public headers.
- Long sessions: re-read the `progress.md` tail and `next` output rather than trusting memory of earlier
  sprints. The files are the truth; the conversation is not.
- Never edit `profile.json`, ADRs, or the `milestones.json` fields other than through `builder_ctl.py`
  (status, attempts, base_commit, evidence, fallback_history).

## 8. Stop conditions

| Condition | Action |
| --- | --- |
| exit 3 from `record-fail` | **invoke `engine-architect`** `escalate` |
| deliverable needs a decision no ADR covers | stop, **invoke `engine-architect`** `extend` |
| gate cannot run on this host (no ASAN runtime, no GPU backend) | the gate fails with that reason; report it, never skip it |
| host change process requires a proposal | stop at the proposal; see `references/host-cooperation.md` |
| user interrupts | `builder_ctl.py log` the current state, leave the tree clean or stashed with a named message |
