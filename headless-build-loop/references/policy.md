# Permission policy

The builder runs with `--permission-prompt-tool mcp__loopgate__approve`. Each tool call that
Claude Code would otherwise ask about goes to the gate, which answers from the round's effective
policy (`.autoloop/items/<item>/<round>/policy.json`). No person is asked during a run.

## Decision order

| Tool | Rule |
|---|---|
| `Write`, `Edit`, `MultiEdit`, `NotebookEdit` | outside project: deny. `deny_paths` or protected plan documents: deny. `write_paths`: allow. Else deny. |
| `Read`, `Glob`, `Grep`, `LS` | outside project or `deny_paths`: deny. Else allow. |
| `Bash` | `commands.deny` pattern: deny. Contains `; & \| < > ` `` ` `` `$(` or a newline: allow only when listed literally (validators always are). `commands.allow` pattern: allow. Else unknown. |
| `WebFetch`, `WebSearch` | allow only when `web: true` |
| `allow_tools` entries | allow |
| anything else | unknown |

Unknown means: deny, and file a permission request in the inbox so you can widen the policy for
the next run. Denials are final for the round; the builder is told not to retry them, and they
are listed in the next round's feedback.

## Effective policy per round

- **Build rounds**: your `write_paths`, plus the decisions file and the item's task list.
- **Prepare rounds**: only the plan outputs (the task list; for Spec Kit also `plan.md` when
  missing) and the decisions file. No product code.
- **Always**: the item's plan documents are protected; your validators are allowed verbatim.

## Patterns

- Paths are project-relative, matched with `fnmatch`: `*` crosses `/`; `**/x` also matches `x` at
  the root; `dir/**` also matches `dir` itself. Symlinks are resolved before matching.
- Commands are matched against the full command string. `npm test*` allows
  `npm test -- --ci` but never `npm test; rm -rf ~` (the meta-character rule comes first).

## Known limits

- Claude Code allows reads inside the working directory without consulting the gate, so
  `deny_paths` for reads are also passed as `--disallowedTools Read(<pattern>)` rules. This is
  best effort; keep secrets out of the project tree.
- `ls *` can list outside the project. Leave it out of `commands.allow` where that matters.
- Commands run as you, with your environment. The gate limits what the builder asks to do; it
  is not a sandbox. Run untrusted plans in a container or VM.
