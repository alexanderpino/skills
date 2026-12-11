# Host-framework cooperation

The target repository may already run its own agent framework: role agents, path-scoped rules, a
project config, instruction files with a Definition of Done, a change-proposal process, a session
checkpoint and hooks. This skill detects all of it generically, writes `.engine/host-conventions.json`
(`assets/schemas/host-conventions.schema.json`) and then behaves as a well-mannered guest: the host owns
the process, the stricter side owns engineering.

## 1. Detection signals (`architect_ctl.py discover-host --root .`)

| signal | where | becomes |
| --- | --- | --- |
| role agents | `.claude/agents/*.md` frontmatter `name`, `description`, `tools`, `model` | `roles[]` with `domains` by description keywords |
| path rules | `.claude/rules/*.md` with a `paths:` glob list | `rules[]` |
| project config | `project.yaml` (merged with `project.local.yaml`): `engine.name`, `engine.code_root`, `engine.test_root`, `commands.build`, `commands.test`, `docs.adr_dir`, `docs.adr_glob`, `modes.automation`, `performance.*`, `platforms` | `config.*` |
| instruction files | `AGENTS.md`, `CLAUDE.md` and similar agent instruction files | `instruction_files[]`; "Definition of Done" heading ⇒ `definition_of_done`; "Must not" items and phrases forbidding unrequested commits ⇒ policies |
| existing ADRs | `docs.adr_dir`, else the first existing of `docs/architecture/decisions`, `docs/adr`, `docs/architecture/adr`, else `.engine/adr`; glob from the file names (`ADR-*.md` or `NNNN-*.md`) | `config.adr_dir`, `config.adr_glob` |
| change proposals | a change-proposal directory (`changes/`, `proposals/` or a proposal tool's own directory) | `policies.change_process = {kind: proposal_dir, path}` |
| session checkpoint | a `*session-state/*.md` file, or a `.md` path on an instruction-file line that mentions "checkpoint" | `policies.session_checkpoint` |
| process skills | `.claude/skills/*/SKILL.md`, `.agents/skills/*/SKILL.md` | `process_skills[]` with purpose `adr`, `code_review`, `gate_check`, `story`, `test_setup`, `release`, `change_proposal`, `other` |
| hooks | settings hooks, git hooks, pre-commit config | `policies.never_bypass_hooks: true` (always) |

`framework_detected` is `true` when roles, rules or a config file exist. Re-run at every session start
(engine-builder's `preflight` does too): the host may have changed.

## 2. `.engine/host-conventions.json` fields

`schema_version`, `discovered_utc`, `framework_detected`, `instruction_files`, `config` {`file`,
`engine_name`, `code_root`, `test_root`, `build_cmd`, `test_cmd`, `adr_dir`, `adr_glob`,
`automation_mode` (`collaborative | guided | autonomous | unknown`), `performance`, `platforms`},
`policies` {`write_policy` (`auto | ask_major | ask_all`), `commit_policy` (`auto | ask`),
`rollback_strategy` (`stash_then_reset | reset_hard`), `change_process`, `session_checkpoint`,
`never_bypass_hooks`}, `roles`, `role_bindings` (one entry per blueprint, role name or `null`),
`review_roles` {`architecture`, `qa`, `security`, `performance`}, `rules`, `process_skills`,
`definition_of_done` {`file`, `heading`}.

## 3. Precedence

| kind of rule | winner | examples |
| --- | --- | --- |
| process | **host** | who may write, when to commit, how changes are approved, where ADRs live and how they are numbered, which commands build and test |
| engineering | **stricter** | host path rules ∪ engine-builder forbidden patterns ∪ host Definition of Done ∪ milestone gates; performance: higher fps, lower latency, lower memory budget |
| product scope | prompt + host | host `config.platforms` seeds `target_platforms`; the prompt may add, never silently drop |

Build and test commands (process, host wins): when `config.build_cmd` / `config.test_cmd` are set, the
generated `scripts/verify.py` runs `build_cmd` for the `configure` + `build` gates and `test_cmd` for the
`unit` gate instead of the CMake presets; warnings are then counted from the build log for the `ratchet`
gate. `config.code_root` / `config.test_root` locate the host's code and tests; module-local tests the
host already runs (tests beside the code under `code_root`) are honoured where they are, never moved
into `tests/unit/`. Brown-field details: `references/brownfield-adoption.md`.

## 4. Effective autonomy

Order: `collaborative` < `guided` < `autonomous`. Effective = **min(requested, host `automation_mode`)**;
requested `co_architect` counts as `guided`.

| effective | `write_policy` | `commit_policy` |
| --- | --- | --- |
| `collaborative` | `ask_all` | `ask` |
| `guided` | `ask_major` | `ask` |
| `autonomous` | `auto` | `auto` |

- Any instruction-file phrase forbidding unrequested commits forces `commit_policy: ask`, whatever the mode.
- Host mode `unknown` (or no framework) imposes nothing: `discover-host` writes `auto`/`auto`.
  `validate` checks the recorded policies against the host mode.
- **The CLIs enforce only the host side.** `.engine/host-conventions.json` stores the host-derived
  policies; the requested mode is not persisted into them, and `record-m0` / `record-pass` check only
  `policies.commit_policy`. When requested < host (a `co_architect` session on a repo with no framework,
  or an `autonomous` host), the recorded policy reads `auto` while the effective one is `ask`. The agent
  enforces the requested side itself: present the changeset, wait for the human's approval, and only
  then run `record-m0` (or let engine-builder run `record-pass`). Never commit early because the CLI
  would let it.
- "Major" under `ask_major`: profile, milestones, ADRs, build-system files, public headers under
  `engine/*/include/`, deletions, anything outside the current milestone's module paths.

## 5. Approval batching

In ask modes, present **one changeset per approval**: file list with line counts, a one-paragraph
summary, the gates it will run, the ADRs it adds. One approval covers the changeset. Never ask per file
unless the host's instruction file explicitly demands per-file approval. A rejected changeset is revised
and re-presented whole. Commits: `record-m0 --root . --commit-approved` (and engine-builder's
`record-pass --commit-approved`) only after the human approved that commit. When the *recorded*
`commit_policy` is `ask`, a call without the flag exits 1 "commit approval required" and changes
nothing; when it is `auto` but the effective policy is `ask` (§4), the CLI does not stop you, so the
agent withholds the call until approval.

## 6. ADRs in a host repo

- Directory and filename pattern: `config.adr_dir` + `config.adr_glob`; number = next free number in
  that directory. Never reuse or duplicate a number; reference inherited ADRs by id.
- Format: the host's ADR process skill or template when one exists, plus this skill's mandatory sections
  (Fallback, Performance Impact, Platform matrix from `assets/templates/adr-template.md`): stricter wins.
- `new-adr --root . --title T` resolves the host directory itself; do not hand-number.

## 7. Change-proposal flow

When `policies.change_process.kind == proposal_dir`:
1. `extend --root . --feature "<feature>"` adds the new milestone with status `blocked` and writes
   `.engine/proposals/<slug>.json` + `.md`; no ADR yet. Nothing the builder can start has changed.
2. Mirror the proposal into the host's proposal directory through the host's own process and format,
   and let the human (or the host's approval step) approve it there.
3. `extend --root . --approve <slug>` sets the milestone `pending`, writes the ADR, marks the proposal
   approved; then `validate`.
Without a proposal process, `extend` applies directly (ask modes still batch one approval).

## 8. Roles, rules, review

- Path rules: before writing any file, load every host rule whose glob matches its path and obey it.
- Design review: before an ADR goes `Accepted`, if `review_roles.architecture` is bound, invoke that
  role as a subagent with the ADR draft and the profile diff. Answer every objection in the ADR or change
  the decision; never drop one silently. qa/security/performance roles are used by engine-builder.
- `role_bindings` map each blueprint to a host role by description keywords. engine-builder delegates
  implementation of a milestone's blueprint to that role and keeps the gates itself.
- Host roles whose `tools` include `Write` and whose description matches a capability role become
  `agent_role` providers at priority 50
  (`references/capability-and-skill-discovery.md`).
- The Definition of Done heading's items are appended to every milestone's acceptance.

## 9. Session checkpoint

When `policies.session_checkpoint` is set, append exactly one line per transition the architect causes
(M0 done, escalation applied, extend applied), for example:

```
2026-12-11T14:02Z engine-architect M0 done evidence=.engine/evidence/M0.json commit=3f9c2ab
```

Never rewrite earlier lines.

## 10. Never

- Never edit the host's `.claude/`, instruction files, hooks, or hook configuration.
- Never bypass a hook: no `--no-verify`, no overriding the hooks path, no disabling via environment. A
  failing hook is a failing gate: fix the cause, or stop and report.
- Never name the host framework in files this skill writes; refer to "host roles", "host rules".
- Never let a skill default override a host process rule, and never let a host rule weaken a gate.
