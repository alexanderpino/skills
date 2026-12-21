#!/usr/bin/env bash
# Blocks a write to a protected path. Paths and messages: .claude/studio/protected.tsv,
# generated from [[protect]] in .studio/studio.toml. Exit 2 blocks; stderr is the reason.
# Write and Edit: the file_path. Bash, best effort: the targets of > and >>, tee, the
# destination of cp, mv and install, and the files of sed -i. Not caught: a path built at
# run time (a variable, a script, python -c), a quoted path with spaces, and deletions.
norm() { printf '%s' "$1" | tr '\\' '/' | sed -E 's#/+#/#g; s#^/([A-Za-z])/#\1:/#'; }
lower() { printf '%s' "$1" | tr '[:upper:]' '[:lower:]'; }
field() { printf '%s' "$input" | sed -nE "s/.*\"$1\"[[:space:]]*:[[:space:]]*\"(([^\"\\\\]|\\\\.)*)\".*/\\1/p" | head -n 1; }
input=$(cat)
root=$(norm "${CLAUDE_PROJECT_DIR:-$PWD}")
table="$root/.claude/studio/protected.tsv"
[ -f "$table" ] || exit 0

# Candidate paths a Bash command writes, one per line.
bash_targets() {
  printf '%s\n' "$1" | sed -E 's/\\"/"/g; s/\\\\/\\/g; s/\\n/\n/g' \
    | sed -E 's/[0-9]*>&[0-9-]+//g; s/[0-9&]*>+/ > /g; s/\|\||&&|[|;&]/\n/g' | tr -d "\"'" \
    | awk '{
        cmd = ""; n = 0; inplace = 0
        for (i = 1; i <= NF; i++) {
          w = $i
          if (w == ">") { if (i < NF) print $(++i); continue }
          if (cmd == "" && (w ~ /^[A-Za-z_][A-Za-z0-9_]*=/ || w == "sudo" || w == "command")) continue
          if (cmd == "") { cmd = w; sub(/.*\//, "", cmd); continue }
          if (cmd == "sed" && (w ~ /^-i/ || w ~ /^--in-place/)) { inplace = 1; continue }
          if (w ~ /^-/) continue
          args[++n] = w
        }
        if (cmd == "tee" || (cmd == "sed" && inplace)) for (j = 1; j <= n; j++) print args[j]
        else if ((cmd == "cp" || cmd == "mv" || cmd == "install") && n > 1) print args[n]
      }'
}

check() {
  file=$(norm "$1")
  rel="$file"
  case "$(lower "$file")" in
    "$(lower "$root")"/*) rel="${file:$((${#root} + 1))}" ;;
  esac
  rel="${rel#./}"
  while IFS=$'\t' read -r pattern message; do
    [ -n "$pattern" ] || continue
    # shellcheck disable=SC2254
    case "$rel" in
      $pattern) echo "Protected path $rel: $message" >&2; exit 2 ;;
    esac
  done < "$table"
}

file=$(field file_path)
if [ -n "$file" ]; then
  check "$file"
else
  command=$(field command)
  [ -n "$command" ] || exit 0
  while IFS= read -r target; do
    [ -n "$target" ] && check "$target"
  done <<< "$(bash_targets "$command")"
fi
exit 0
