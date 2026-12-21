# Rules by path

Before changing a file, read the rule whose paths match it. Claude Code loads the matching rule by itself; any other agent reads it from this table. Generated from `.studio/studio.toml`.

<!-- studio:begin rules-by-path -->
| Paths | Rule | Owner | Applies when |
|---|---|---|---|
| `src/**` | `.claude/rules/frontend-code.md` | `frontend-developer` | always |
<!-- studio:end rules-by-path -->
