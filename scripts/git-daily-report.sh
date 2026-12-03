#!/usr/bin/env bash
# Daily git operations collector for Skeyenet/Claude-Projexts.
# Emits a single JSON document on stdout. Requires: git, gh (authenticated), jq.
# Usage: scripts/git-daily-report.sh [repo-path]   (defaults to repo containing this script)
set -euo pipefail

ROOT="${1:-$(cd "$(dirname "$0")/.." && pwd)}"
cd "$ROOT"
OWNER_REPO="$(git remote get-url origin | sed -E 's#.*github.com[:/]##; s#\.git$##')"
API="repos/${OWNER_REPO}"
NOW_UTC="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
TODAY="$(date -u +%F)"

git fetch --all --prune -q 2>/dev/null || true

# ---- commits -------------------------------------------------------------
commits_json="$(git log --all --date=iso-strict --pretty=format:'%H%x1f%h%x1f%an%x1f%ae%x1f%ad%x1f%s%x1f%P' \
  | awk -F'\x1f' 'BEGIN{ORS=""; print "["} {if(NR>1)print ","; gsub(/"/,"\\\"",$6);
      printf "{\"sha\":\"%s\",\"short\":\"%s\",\"author\":\"%s\",\"email\":\"%s\",\"date\":\"%s\",\"subject\":\"%s\",\"merge\":%s}",
      $1,$2,$3,$4,$5,$6,(split($7,p," ")>1?"true":"false")} END{print "]"}')"
[ -z "$commits_json" ] && commits_json="[]"

since_epoch_24h=$(( $(date +%s) - 86400 ))
since_epoch_7d=$(( $(date +%s) - 7*86400 ))
since_epoch_30d=$(( $(date +%s) - 30*86400 ))
c24="$(git rev-list --all --count --since="@${since_epoch_24h}")"
c7="$(git rev-list --all --count --since="@${since_epoch_7d}")"
c30="$(git rev-list --all --count --since="@${since_epoch_30d}")"
ctotal="$(git rev-list --all --count)"
default_branch="$(gh api "$API" --jq .default_branch)"
last_commit_ts="$(git log -1 --format=%ct "origin/${default_branch}" 2>/dev/null || git log -1 --format=%ct)"
days_since_push=$(( ( $(date +%s) - last_commit_ts ) / 86400 ))

# churn over last 30 days
churn="$(git log --all --since="@${since_epoch_30d}" --numstat --pretty=tformat: \
  | awk '{a+=$1; d+=$2} END{printf "{\"added\":%d,\"deleted\":%d}", a+0, d+0}')"

# per-file line counts
files_json="$(git ls-files | while read -r f; do printf '{"path":"%s","lines":%d}\n' "$f" "$(wc -l < "$f")"; done | jq -s '.')"

# ---- local branches -----------------------------------------------------
local_branches="$(git for-each-ref --format='%(refname:short)|%(upstream:short)|%(upstream:track)|%(objectname:short)' refs/heads \
  | jq -R -s 'split("\n") | map(select(length>0) | split("|") | {name:.[0], upstream:.[1], track:.[2], sha:.[3]})')"
merged_remote="$(git branch -r --merged "origin/${default_branch}" | sed 's/^ *//' | { grep -v -e "origin/${default_branch}$" -e HEAD || true; } | jq -R -s 'split("\n")|map(select(length>0))')"
unmerged_remote="$(git branch -r --no-merged "origin/${default_branch}" | sed 's/^ *//' | { grep -v HEAD || true; } | jq -R -s 'split("\n")|map(select(length>0))')"
dirty="$(git status --porcelain | wc -l | tr -d ' ')"
stashes="$(git stash list | wc -l | tr -d ' ')"
tags="$(git tag -l | jq -R -s 'split("\n")|map(select(length>0))')"

# ---- GitHub -------------------------------------------------------------
repo_meta="$(gh api "$API" --jq '{name,full_name,private,visibility,default_branch,created_at,updated_at,pushed_at,size,open_issues_count,forks_count,stargazers_count,watchers_count,has_issues,archived,description,topics,license:(.license.spdx_id // null),delete_branch_on_merge,allow_squash_merge,allow_merge_commit,allow_rebase_merge,allow_auto_merge,security:(.security_and_analysis // {} | with_entries(.value = .value.status))}')"
prs="$(gh api "${API}/pulls?state=all&per_page=100" --jq '[.[] | {number,title,state,draft,user:.user.login,head:.head.ref,base:.base.ref,created_at,updated_at,merged_at,closed_at,merge_commit_sha,html_url}]')"
issues="$(gh api "${API}/issues?state=all&per_page=100" --jq '[.[] | select(.pull_request==null) | {number,title,state,created_at,closed_at,html_url}]')"
remote_branches="$(gh api "${API}/branches?per_page=100" --jq '[.[] | {name, protected, sha:.commit.sha[0:7]}]')"
workflows="$(gh api "${API}/actions/workflows" --jq '{total:.total_count, items:[.workflows[]|{name,path,state}]}')"
runs="$(gh api "${API}/actions/runs?per_page=20" --jq '{total:.total_count, items:[.workflow_runs[]|{name,status,conclusion,created_at,head_branch}]}')"
contributors="$(gh api "${API}/contributors" --jq '[.[] | {login, contributions}]')"
releases="$(gh api "${API}/releases" --jq 'length')"
protection_raw="$(gh api "${API}/branches/${default_branch}/protection" 2>/dev/null || true)"
rules_raw="$(gh api "${API}/rules/branches/${default_branch}" 2>/dev/null || true)"   # rules in effect from active rulesets
classic_json="$(printf '%s' "${protection_raw:-{\}}" | jq -c 'if (type!="object") or has("status") or (length==0) then {} else . end')"
rules_json="$(printf '%s' "${rules_raw:-[]}" | jq -c 'if type=="array" then [.[].type] else [] end')"
protection="$(jq -c -n --argjson p "$classic_json" --argjson r "$rules_json" '$p + {rules:$r, classic:(($p|length)>0), protected:((($p|length)>0) or (($r|length)>0))}')"
dependabot="$(gh api "${API}/dependabot/alerts?per_page=1" >/dev/null 2>&1 && echo '"enabled"' || echo '"disabled_or_no_access"')"
# Traffic needs push access; a workflow token gets 403, so fall back to nulls (not zeros) when the payload has no count.
views="$(gh api "${API}/traffic/views" 2>/dev/null || true)"
echo "$views" | jq -e '.count' >/dev/null 2>&1 || views='{"count":null,"uniques":null,"views":[],"available":false}'
clones="$(gh api "${API}/traffic/clones" 2>/dev/null || true)"
echo "$clones" | jq -e '.count' >/dev/null 2>&1 || clones='{"count":null,"uniques":null,"clones":[],"available":false}'
events="$(gh api "${API}/events?per_page=30" --jq '[.[] | {type, actor:.actor.login, created_at, ref:.payload.ref, action:.payload.action}]' 2>/dev/null || echo '[]')"

# ---- health flags ----------------------------------------------------------
pr_open="$(echo "$prs" | jq '[.[]|select(.state=="open")]|length')"
pr_merged="$(echo "$prs" | jq '[.[]|select(.merged_at!=null)]|length')"
issues_open="$(echo "$issues" | jq '[.[]|select(.state=="open")]|length')"
has_ci="$(echo "$workflows" | jq '.total > 0')"
is_protected="$(echo "$protection" | jq '.protected // false')"
stale_merged_count="$(echo "$merged_remote" | jq 'length')"

TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
for v in repo_meta commits_json churn files_json local_branches remote_branches merged_remote unmerged_remote tags prs issues workflows runs contributors protection dependabot views clones events; do
  printf '%s' "${!v}" > "$TMP/$v.json"
done
cat > "$TMP/velocity.json" <<EOV
{"last_24h":$c24,"last_7d":$c7,"last_30d":$c30,"total":$ctotal,"days_since_last_push":$days_since_push}
EOV
cat > "$TMP/flags.json" <<EOV
{"pr_open":$pr_open,"pr_merged":$pr_merged,"issues_open":$issues_open,"has_ci":$has_ci,"default_branch_protected":$is_protected,"stale_merged_branches":$stale_merged_count}
EOV
cat > "$TMP/wt.json" <<EOV
{"dirty_files":$dirty,"stashes":$stashes,"releases":$releases}
EOV

jq -n \
  --arg generated_at "$NOW_UTC" --arg report_date "$TODAY" --arg repo "$OWNER_REPO" --arg default_branch "$default_branch" \
  --slurpfile repo_meta "$TMP/repo_meta.json" --slurpfile commits "$TMP/commits_json.json" --slurpfile velocity "$TMP/velocity.json" \
  --slurpfile churn "$TMP/churn.json" --slurpfile files "$TMP/files_json.json" \
  --slurpfile local_branches "$TMP/local_branches.json" --slurpfile remote_branches "$TMP/remote_branches.json" \
  --slurpfile merged_unpruned "$TMP/merged_remote.json" --slurpfile unmerged "$TMP/unmerged_remote.json" \
  --slurpfile wt "$TMP/wt.json" --slurpfile tags "$TMP/tags.json" \
  --slurpfile prs "$TMP/prs.json" --slurpfile issues "$TMP/issues.json" --slurpfile workflows "$TMP/workflows.json" --slurpfile runs "$TMP/runs.json" \
  --slurpfile contributors "$TMP/contributors.json" --slurpfile protection "$TMP/protection.json" --slurpfile dependabot "$TMP/dependabot.json" \
  --slurpfile views "$TMP/views.json" --slurpfile clones "$TMP/clones.json" --slurpfile events "$TMP/events.json" --slurpfile flags "$TMP/flags.json" \
  '{generated_at:$generated_at, report_date:$report_date, repo:$repo, default_branch:$default_branch, repo_meta:$repo_meta[0],
    velocity:$velocity[0], churn_30d:$churn[0], files:$files[0], commits:$commits[0],
    branches:{local:$local_branches[0], remote:$remote_branches[0], merged_unpruned:$merged_unpruned[0], unmerged:$unmerged[0]},
    working_tree:{dirty_files:$wt[0].dirty_files, stashes:$wt[0].stashes}, tags:$tags[0],
    pull_requests:$prs[0], issues:$issues[0], ci:{workflows:$workflows[0], runs:$runs[0]},
    contributors:$contributors[0], releases:$wt[0].releases, security:{protection:$protection[0], dependabot:$dependabot[0]},
    traffic:{views:$views[0], clones:$clones[0]}, events:$events[0], flags:$flags[0]}'
