# Changing the studio

`.studio/studio.toml` holds the structure: roles, places, rules, workflows,
gates, settings. The script owns each file's frontmatter and the text between
`studio:begin` and `studio:end` markers. Everything else is written by hand and
stays as written.

To add or change a role, rule, workflow, gate or setting, start the
domain-studio skill (`/domain-studio` in Claude Code) and ask for an extend run.
By hand, with `<skill>` the folder the skill is installed in (`py -3` in place
of `python3` on Windows):

1. Edit `.studio/studio.toml`.
2. Run `python3 <skill>/scripts/studio.py validate --root .`, then `coverage` to see what the change leaves unowned or unreviewed.
3. Run `python3 <skill>/scripts/studio.py scaffold --root .`. It writes new files as stubs and updates frontmatter and blocks in existing ones.
4. Write the body of each new file. `status --files` lists the stubs.
5. `lint` must pass.

A new role states its `basis`: the person, document or source that shows the
role exists in a professional organisation of this kind. To remove something,
delete its row and its file; `lint` reports a file with no row as an orphan.
The rules for writing a workflow or a gate are in `.claude/docs/checks.md`.
