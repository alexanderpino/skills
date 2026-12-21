#!/usr/bin/env bash
# Audit trail: one line per agent start and stop, next to the checkpoint.
cd "${CLAUDE_PROJECT_DIR:-.}" 2>/dev/null || exit 0
input=$(cat)
field() { printf '%s' "$input" | sed -nE "s/.*\"$1\"[[:space:]]*:[[:space:]]*\"([^\"]*)\".*/\1/p" | head -n 1; }
log="$(dirname "{{checkpoint}}")/agents.log"
mkdir -p "$(dirname "$log")"
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $(field hook_event_name) $(field agent_type)" >> "$log"
exit 0
