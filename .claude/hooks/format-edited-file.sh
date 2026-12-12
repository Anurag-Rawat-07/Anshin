#!/bin/sh
# PostToolUse hook: format the file Claude just edited. Never blocks or fails an edit.
#   .py       -> ruff format (repo settings in pyproject.toml), if ruff is on PATH
#   .ts/.tsx  -> prettier from apps/web/node_modules (installed by `npm install` there)
file=$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("tool_input",{}).get("file_path",""))' 2>/dev/null)
[ -n "$file" ] && [ -f "$file" ] || exit 0
root="${CLAUDE_PROJECT_DIR:-$(pwd)}"
case "$file" in
  *.py)
    command -v ruff >/dev/null 2>&1 && ruff format --quiet "$file" >/dev/null 2>&1 ;;
  *.ts|*.tsx)
    p="$root/apps/web/node_modules/.bin/prettier"
    [ -x "$p" ] && (cd "$root/apps/web" && "$p" --write --log-level silent "$file") >/dev/null 2>&1 ;;
esac
exit 0
