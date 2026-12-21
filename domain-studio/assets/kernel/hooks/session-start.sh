#!/usr/bin/env bash
# Orientation at session start. What this prints becomes context for Claude.
cd "${CLAUDE_PROJECT_DIR:-.}" 2>/dev/null || exit 0
name=$(sed -n 's/^name *= *"\(.*\)" *$/\1/p' .studio/studio.toml 2>/dev/null | head -n 1)
echo "Studio: ${name:-name not found in .studio/studio.toml}"
if [ -f "{{config}}" ]; then
  echo "Settings ({{config}}):"
  grep -E '^[A-Za-z_.-]+ *=' "{{config}}" | sed 's/^/  /'
else
  echo "Settings: {{config}} is missing, so no setting was read."
fi
if git rev-parse --git-dir >/dev/null 2>&1; then
  echo "Branch: $(git branch --show-current 2>/dev/null)"
  git log --oneline -3 2>/dev/null | sed 's/^/  /'
fi
if [ -s "{{checkpoint}}" ]; then
  echo "Checkpoint ({{checkpoint}}), first 40 lines:"
  head -n 40 "{{checkpoint}}"
else
  echo "Checkpoint: {{checkpoint}} is empty; no work in progress is recorded."
fi
exit 0
