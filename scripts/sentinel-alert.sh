#!/usr/bin/env bash
# Open one GitHub issue per new critical sentinel finding.
# Used by .github/workflows/sentinel.yml after scripts/git-sentinel.py.
# Usage: scripts/sentinel-alert.sh <result.json>
# Env:   GH_TOKEN (for gh), GITHUB_REPOSITORY (owner/name), GITHUB_RUN_ID (optional),
#        DRY_RUN=1 prints what it would send instead of calling the API.
set -euo pipefail

result="${1:?usage: sentinel-alert.sh result.json}"
repo="${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}"
label="sentinel-critical"
run_url="${GITHUB_SERVER_URL:-https://github.com}/$repo/actions/runs/${GITHUB_RUN_ID:-0}"

api() {
  if [ "${DRY_RUN:-0}" = "1" ]; then
    echo "DRY: gh api $*" >&2
    case "$1" in -X) return 0 ;; *) echo "[]" ;; esac
    return 0
  fi
  gh api "$@"
}

n="$(jq '.critical | length' "$result")"
if [ "$n" = "0" ]; then
  echo "no critical findings"
  exit 0
fi

# The label is created once; a 422 on later runs is expected and ignored.
api -X POST "repos/$repo/labels" -f name="$label" -f color="B60205" \
  -f description="Critical finding raised by the hourly sentinel" >/dev/null 2>&1 || true

open_titles="$(api "repos/$repo/issues?labels=$label&state=open&per_page=100" --jq '[.[].title] | join("\n")')"
checked_at="$(jq -r .checked_at "$result")"
created=0

while IFS= read -r f; do
  code="$(jq -r .code <<<"$f")"
  title="[sentinel] $code: $(jq -r .title <<<"$f")"
  if grep -Fq "[sentinel] $code:" <<<"$open_titles"; then
    echo "an open issue already exists for $code; not opening another"
    continue
  fi
  # This repository may be public. A secret's location is never written into an issue.
  case "$code" in
    SECRET_COMMITTED|SENSITIVE_FILE)
      detail="A credential-shaped string or a sensitive file was committed. Details are withheld from this issue because the repository may be public. Rotate the credential now, then purge it from history."
      evidence="withheld; see the workflow run log" ;;
    *)
      detail="$(jq -r '.detail // "-"' <<<"$f")"
      evidence="$(jq -r '.evidence // "-"' <<<"$f")" ;;
  esac
  body="$(jq -rn --arg at "$checked_at" --arg d "$detail" --arg ev "$evidence" --arg run "$run_url" \
    '"**Severity:** critical\n**Detected:** \($at)\n\n\($d)\n\n**Evidence:** `\($ev)`\n\n_Raised by the hourly sentinel ([run](\($run))). Close this issue once the condition is fixed. The sentinel does not reopen it; a later finding with the same code opens a new issue only while none is open._"')"
  if [ "${DRY_RUN:-0}" = "1" ]; then printf 'DRY: title=%s\nDRY: body=%s\n' "$title" "$body" >&2; fi
  api -X POST "repos/$repo/issues" -f title="$title" -f body="$body" -f "labels[]=$label" --jq '.html_url' \
    || echo "failed to open an issue for $code" >&2
  created=$((created + 1))
done < <(jq -c '.critical[]' "$result")

echo "critical findings: $n, issues opened: $created"
