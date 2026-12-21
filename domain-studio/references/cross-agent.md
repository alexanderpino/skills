# What each agent tool loads

Checked against each tool's own documentation on 2026-11-19. Check again before
relying on a limit; these change.

## Claude Code

| What | Fact | Source |
|---|---|---|
| Index | Reads `CLAUDE.md`. Reads `AGENTS.md` by itself only when no `CLAUDE.md` exists in the folder or above; otherwise `CLAUDE.md` needs a line `@AGENTS.md`. Imports resolve from the importing file, at most four hops deep | code.claude.com/docs/en/memory.md |
| Rules | `.claude/rules/**/*.md`. Frontmatter `paths:` (a YAML list of globs) scopes a rule to matching files. A rule without `paths` loads in every session | same |
| Agents | `.claude/agents/<name>.md`. Frontmatter used here: `name`, `description`, `tools`, `model` (`sonnet`, `opus`, `haiku`, `fable`, a full id, `inherit`), `effort` (`low` to `max`), `maxTurns`. Unknown keys are ignored without a warning | code.claude.com/docs/en/sub-agents.md |
| Skills | `.claude/skills/<name>/SKILL.md`. Frontmatter used here: `name`, `description`, `argument-hint`, `allowed-tools`, `model`, `disable-model-invocation`. The description is cut at 1,536 characters in the listing | code.claude.com/docs/en/skills.md |
| Hooks | Registered in `.claude/settings.json` by event. On `PreToolUse`, exit code 2 blocks the call and stderr is the reason Claude sees. On `SessionStart`, stdout at exit 0 becomes context. `$CLAUDE_PROJECT_DIR` is the project folder | code.claude.com/docs/en/hooks.md |
| Permissions | `permissions.allow`, `ask`, `deny`. Bash rules are written `Bash(git push *)` | code.claude.com/docs/en/permissions.md |

Because unknown frontmatter keys are ignored silently, a typo there disables a
setting without a message. `scaffold` writes the frontmatter and `lint` reports
drift, so change frontmatter through the spec.

## Other tools

| Tool | Fact | Source |
|---|---|---|
| Codex CLI | Reads `AGENTS.md` from the repository root down to the working folder, root first; later files override. Limit `project_doc_max_bytes`, 32 KiB by default. Its own skills folder is `.agents/skills/<name>/SKILL.md` | learn.chatgpt.com/docs/agent-configuration/agents-md, learn.chatgpt.com/docs/build-skills |
| GitHub Copilot | The coding agent and code review read `AGENTS.md` at the root and nested; the nearest wins. In VS Code the root file is read when `chat.useAgentsMdFile` is on; nested files need `chat.useNestedAgentsMdFiles`, experimental and off by default | docs.github.com/en/copilot/how-tos/configure-custom-instructions/add-repository-instructions |
| Gemini CLI | Reads `GEMINI.md`. Reads `AGENTS.md` only when it is added to `context.fileName` | geminicli.com/docs/cli/gemini-md/ |

## What this means for a studio

- `AGENTS.md` is the one index. It holds the working agreement and pointers; the tables it points to live in `.claude/docs/`, so every tool reaches them by reading a file.
- Roles, rules and workflows are loaded automatically only by Claude Code. Another tool follows the pointers: it reads a role file as a brief, finds the rule for a path in `.claude/docs/rules-by-path.md`, and follows a workflow's `SKILL.md` step by step. Hooks and deny rules do not exist for it; say so at hand-over if the user works with such a tool.
- Set `index_budget_kb` to the smallest `AGENTS.md` limit among the user's tools (Codex: 32 KiB by default); `lint` fails when the always-loaded files exceed it.
- The studio does not copy skills into `.agents/skills/`. If the user wants Codex to list them, that is a second copy to keep in step; raise it as a question, and do it only on their word.
