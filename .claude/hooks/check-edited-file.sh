#!/usr/bin/env bash
# PostToolUse hook for Edit|Write: run the repo's fast check on the file just
# changed, so a parse or syntax error is caught the moment it is written rather
# than at push. Exit 2 reports the failure back to the model; exit 0 is silent.
set -u
file=$(python3 -c 'import json,sys; print((json.load(sys.stdin).get("tool_input") or {}).get("file_path",""))' 2>/dev/null) || exit 0
[ -n "$file" ] && [ -f "$file" ] || exit 0
case "$file" in
  *.jsx)
    command -v npx >/dev/null 2>&1 || exit 0
    out=$(npx -y esbuild@0.25 "$file" --loader:.jsx=jsx --log-level=error 2>&1 >/dev/null) || { echo "esbuild: $file does not parse: $out" >&2; exit 2; } ;;
  *.py)
    out=$(python3 -m py_compile "$file" 2>&1) || { echo "py_compile: $out" >&2; exit 2; } ;;
  *.sh)
    out=$(bash -n "$file" 2>&1) || { echo "bash -n: $out" >&2; exit 2; } ;;
  *.json)
    out=$(python3 -c "import json,sys; json.load(open(sys.argv[1]))" "$file" 2>&1) || { echo "json: $out" >&2; exit 2; } ;;
  *.yml|*.yaml)
    python3 -c "import yaml" 2>/dev/null || exit 0
    out=$(python3 -c "import yaml,sys; yaml.safe_load(open(sys.argv[1]))" "$file" 2>&1) || { echo "yaml: $out" >&2; exit 2; } ;;
esac
exit 0
