#!/usr/bin/env python3
"""Critical-event sentinel for a GitHub repository.

Compares the repository's current state with the state saved by the previous
run and reports ONLY what is critical (security or function), plus warnings
for the daily report. Read-only: it never writes to the repository or GitHub.

Usage:
  git-sentinel.py --repo DIR [--state PREV.json] [--out-state NEW.json]

stdout: one JSON document:
  {checked_at, repo, first_run, critical: [...], warnings: [...], info: [...],
   errors: [...], checks_run: [...], limitations: [...]}
Each finding: {code, severity, title, detail, evidence}.
Secrets are never printed; matches are redacted to their first 4 characters.
"""
import argparse, json, os, re, subprocess, sys, datetime as dt

ap = argparse.ArgumentParser()
ap.add_argument("--repo", required=True)
ap.add_argument("--state")
ap.add_argument("--out-state")
ap.add_argument("--max-commits", type=int, default=500)
ap.add_argument("--primary", default=None, help="main source file whose presence/parse is a function check")
args = ap.parse_args()

REPO = os.path.abspath(args.repo)
NOW = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
prev = {}
if args.state and os.path.exists(args.state) and os.path.getsize(args.state) > 0:
    try:
        prev = json.load(open(args.state))
    except Exception as e:  # a corrupt state must not silence the sentinel
        prev = {"_corrupt": str(e)}
first_run = not prev or "_corrupt" in prev

critical, warnings, info, errors, checks, limitations = [], [], [], [], [], []

def finding(bucket, code, title, detail, evidence=""):
    bucket.append({"code": code, "severity": {id(critical): "critical", id(warnings): "warning", id(info): "info"}[id(bucket)],
                   "title": title, "detail": detail, "evidence": evidence, "at": NOW})

def sh(cmd, check=False):
    r = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)}: {r.stderr.strip()[:300]}")
    return r.returncode, r.stdout, r.stderr

def gh(path):
    """GET a GitHub REST path. Returns (status, json_or_None)."""
    r = subprocess.run(["gh", "api", path], cwd=REPO, capture_output=True, text=True)
    try:
        body = json.loads(r.stdout) if r.stdout.strip() else None
    except json.JSONDecodeError:
        body = None
    if r.returncode != 0:
        status = (body or {}).get("status") if isinstance(body, dict) else None
        msg = (body or {}).get("message", r.stderr.strip()[:200]) if isinstance(body, dict) else r.stderr.strip()[:200]
        return (int(status) if status else 500), {"_error": msg}
    return 200, body

# ---------------------------------------------------------------- identity
rc, url, _ = sh(["git", "remote", "get-url", "origin"])
owner_repo = re.sub(r"\.git$", "", re.sub(r".*github\.com[:/]", "", url.strip()))
API = f"repos/{owner_repo}"
rc, _, err = sh(["git", "fetch", "--all", "--prune", "-q"])
if rc != 0:
    errors.append(f"git fetch failed: {err.strip()[:200]}")

# ---------------------------------------------------------------- repository
checks.append("repository reachable, not archived/disabled, name unchanged")
st, meta = gh(API)
if st == 404:
    finding(critical, "REPO_UNREACHABLE", "Repository not found on GitHub",
            "The repository returned 404. It may have been deleted, renamed, transferred or made inaccessible to this token.", owner_repo)
    meta = {}
elif st != 200:
    errors.append(f"GitHub API unavailable for repo metadata: {meta.get('_error') if isinstance(meta, dict) else st}")
    meta = {}
else:
    if meta.get("full_name", "").lower() != owner_repo.lower():
        finding(critical, "REPO_RENAMED", "Repository renamed or transferred",
                f"Remote name {owner_repo} now resolves to {meta.get('full_name')}.", meta.get("full_name", ""))
    if meta.get("archived"):
        finding(critical if not prev.get("archived") else info, "REPO_ARCHIVED", "Repository is archived", "Writes are disabled while archived.", "archived=true")
    if meta.get("disabled"):
        finding(critical, "REPO_DISABLED", "Repository disabled by GitHub", "GitHub has disabled this repository.", "disabled=true")

default_branch = meta.get("default_branch") or prev.get("default_branch") or "main"
visibility = meta.get("visibility")
sec = (meta.get("security_and_analysis") or {})
sec_flat = {k: (v or {}).get("status") for k, v in sec.items()} if sec else {}

checks.append("visibility and default branch unchanged")
if meta and not first_run:
    if prev.get("visibility") and visibility and prev["visibility"] != visibility:
        if visibility == "public":
            finding(critical, "VISIBILITY_CHANGED", "Repository is now public",
                    f"Was {prev['visibility']}, now public: the whole history is readable by anyone. If this was not you, your account or token may be compromised.",
                    f"{prev['visibility']} -> {visibility}")
        else:
            finding(warnings, "VISIBILITY_NARROWED", f"Repository visibility changed to {visibility}",
                    f"Was {prev['visibility']}, now {visibility}. Exposure went down, not up; confirm you made this change.",
                    f"{prev['visibility']} -> {visibility}")
    if prev.get("default_branch") and prev["default_branch"] != default_branch:
        finding(critical, "DEFAULT_BRANCH_CHANGED", f"Default branch changed to {default_branch}",
                f"Was {prev['default_branch']}.", f"{prev['default_branch']} -> {default_branch}")

checks.append("GitHub security features not downgraded")
if sec_flat and not first_run and prev.get("security"):
    for key in ("secret_scanning", "secret_scanning_push_protection"):
        if prev["security"].get(key) == "enabled" and sec_flat.get(key) != "enabled":
            finding(critical, "SECURITY_FEATURE_DISABLED", f"{key.replace('_', ' ')} was turned off",
                    "A protection that was on is now off. Turn it back on under Settings, Code security.", f"{key}: enabled -> {sec_flat.get(key)}")

# ---------------------------------------------------------------- protection
checks.append("branch protection or ruleset not removed or weakened")
st, prot = gh(f"{API}/branches/{default_branch}/protection")
classic = st == 200
st2, rules = gh(f"{API}/rules/branches/{default_branch}")  # rules in effect from active rulesets
rule_types = sorted({r.get("type") for r in rules if isinstance(r, dict)}) if isinstance(rules, list) else []
if st2 != 200:
    rule_types = prev.get("rule_types") or []
    errors.append(f"rules/branches/{default_branch} -> {st2}; reused previous ruleset state")
protected = classic or bool(rule_types)
if not first_run and prev.get("protected") and not protected:
    finding(critical, "PROTECTION_REMOVED", f"Branch protection removed from {default_branch}",
            "The default branch had classic protection or an active ruleset at the last check and has neither now.",
            f"protection -> {st}; rules in effect -> {rule_types or 'none'}")
elif not first_run and prev.get("rule_types") and set(prev["rule_types"]) - set(rule_types):
    lost = sorted(set(prev["rule_types"]) - set(rule_types))
    finding(critical, "PROTECTION_WEAKENED", f"Rules removed from {default_branch}: {', '.join(lost)}",
            "Part of the ruleset protecting the default branch is no longer in effect.", ", ".join(lost))

# ---------------------------------------------------------------- branches and history
checks.append("default branch present and history not rewritten")
st, br = gh(f"{API}/branches?per_page=100")
branches = {b["name"]: b["commit"]["sha"] for b in br} if (st == 200 and isinstance(br, list)) else {}
if st != 200:
    errors.append("could not list branches from GitHub; using local refs")
    rc, out, _ = sh(["git", "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/remotes/origin"])
    for line in out.splitlines():
        name, sha = line.split()
        if name != "origin/HEAD":
            branches[name.replace("origin/", "", 1)] = sha

if branches and default_branch not in branches:
    finding(critical, "DEFAULT_BRANCH_MISSING", f"Default branch {default_branch} no longer exists",
            "The default branch is gone from the remote.", ", ".join(sorted(branches)))

cur_default = branches.get(default_branch)
prev_default = prev.get("default_sha")
if cur_default and prev_default and cur_default != prev_default:
    rc, _, _ = sh(["git", "merge-base", "--is-ancestor", prev_default, cur_default])
    if rc != 0:
        rc2, _, _ = sh(["git", "cat-file", "-e", prev_default])
        finding(critical, "HISTORY_REWRITE", f"History of {default_branch} was rewritten (force push)",
                f"The previously recorded head {prev_default[:7]} is no longer an ancestor of the current head {cur_default[:7]}. "
                + ("The old commit still exists locally." if rc2 == 0 else "The old commit is gone from the remote."),
                f"{prev_default[:7]} !ancestor-of {cur_default[:7]}")

prev_branches = prev.get("branches", {}) or {}
for name, sha in prev_branches.items():
    if name not in branches and name != default_branch:
        rc, _, _ = sh(["git", "merge-base", "--is-ancestor", sha, cur_default or "HEAD"])
        if rc == 0:
            finding(info, "BRANCH_DELETED_MERGED", f"Branch {name} deleted (was merged)", "", sha[:7])
        else:
            finding(warnings, "BRANCH_DELETED_UNMERGED", f"Branch {name} deleted with unmerged commits",
                    f"Its head {sha[:7]} is not reachable from {default_branch}. Recoverable via reflog or a local clone only.", sha[:7])

# ---------------------------------------------------------------- new commits
checks.append("new commits scanned for secrets, sensitive files, unknown authors")
rc, out, _ = sh(["git", "log", "--all", "--format=%ae"])
all_authors = sorted(set(out.split()))
known_authors = set(prev.get("known_authors") or ([] if not first_run else all_authors))
if first_run:
    known_authors = set(all_authors)

new_commits = []
for name, sha in branches.items():
    if first_run:
        rc, out, _ = sh(["git", "rev-list", f"--max-count={args.max_commits}", sha])
    else:
        psha = prev_branches.get(name)
        if psha:
            rc, out, _ = sh(["git", "rev-list", f"--max-count={args.max_commits}", sha, f"^{psha}"])
        else:
            # new branch: scan what is not already on the default branch
            rc, out, _ = sh(["git", "rev-list", f"--max-count={args.max_commits}", sha, f"^{prev_default or cur_default or sha}"])
    if rc == 0:
        new_commits += out.split()
seen, ordered = set(), []
for c in new_commits:
    if c not in seen:
        seen.add(c); ordered.append(c)
new_commits = ordered
alerted = set(prev.get("alerted_commits") or [])

SECRET_PATTERNS = [
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b|\bgithub_pat_[A-Za-z0-9_]{60,}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("Private key block", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY(?: BLOCK)?-----")),
    ("Stripe live key", re.compile(r"\bsk_live_[A-Za-z0-9]{16,}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("Anthropic API key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b")),
    ("OpenAI API key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9]{32,}\b")),
    ("Generic credential assignment", re.compile(r"(?i)\b(?:api[_-]?key|secret[_-]?key|access[_-]?token|auth[_-]?token|password|passwd)\b\s*[:=]\s*['\"][^'\"\s]{12,}['\"]")),
    ("Connection string with password", re.compile(r"(?i)\b(?:postgres|mysql|mongodb(?:\+srv)?|redis|amqp)://[^:\s/]+:[^@\s]{6,}@")),
]
SENSITIVE_PATHS = re.compile(r"(?i)(^|/)(\.env(\..+)?|\.npmrc|\.netrc|\.pypirc|id_rsa|id_ed25519|id_ecdsa|credentials\.json|service[-_]?account.*\.json|.*\.pem|.*\.key|.*\.p12|.*\.pfx|.*\.kdbx|.*\.keystore|\.aws/credentials)$")
SCAN_EXCLUDE = re.compile(r"(^|/)(git-sentinel\.py|.*\.lock|package-lock\.json|.*\.min\.js|.*\.svg|.*\.map)$")
PLACEHOLDER = re.compile(r"(?i)(example|placeholder|your[_-]?|xxxx|\{\{|<[a-z_]+>|dummy|changeme|redacted)")

def redact(s):
    return s[:4] + "…" + "*" * min(12, max(0, len(s) - 4))

default_reach = set()
if cur_default:
    rc, out, _ = sh(["git", "rev-list", cur_default])
    default_reach = set(out.split())

for sha in new_commits:
    rc, out, _ = sh(["git", "show", "-s", "--format=%ae%x1f%an%x1f%P%x1f%s", sha])
    if rc != 0:
        continue
    email, name, parents, subject = out.rstrip("\n").split("\x1f")
    is_merge = len(parents.split()) > 1
    on_default = sha in default_reach
    # GitHub's own bots (dependabot[bot], github-actions[bot]) author commits from a fixed noreply address; they are not unknown humans
    github_bot = re.fullmatch(r"\d+\+[\w.-]+\[bot\]@users\.noreply\.github\.com", email) is not None
    if github_bot:
        known_authors.add(email)
    if email not in known_authors and f"{sha}:AUTHOR" not in alerted:
        bucket = critical if on_default else warnings
        finding(bucket, "UNKNOWN_AUTHOR", f"Commit by unknown author {name}" + (" on the default branch" if on_default else ""),
                f"Author email has never appeared in this repository before. If you did not make or merge this commit, treat it as a possible account compromise and check Settings, Security log.",
                f"{sha[:7]} {email} \"{subject[:60]}\"")
        alerted.add(f"{sha}:AUTHOR")
    if is_merge:
        continue
    # files added/modified in this commit
    rc, names, _ = sh(["git", "show", "--format=", "--name-status", "--no-renames", sha])
    paths = []
    for line in names.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2 and parts[0][0] in "AM":
            paths.append(parts[-1])
    for p in paths:
        if SENSITIVE_PATHS.search(p) and f"{sha}:SENSITIVE:{p}" not in alerted:
            finding(critical, "SENSITIVE_FILE", f"Sensitive file committed: {p}",
                    "A credential or key-type file was added or changed. Remove it from history and rotate anything it contained.", f"{sha[:7]} {p}")
            alerted.add(f"{sha}:SENSITIVE:{p}")
        rc, size, _ = sh(["git", "cat-file", "-s", f"{sha}:{p}"])
        if rc == 0 and size.strip().isdigit() and int(size) > 5 * 1024 * 1024:
            finding(warnings, "LARGE_FILE", f"Large file committed: {p} ({int(size)//1024//1024} MB)",
                    "Binary or large files bloat every clone; consider Git LFS or excluding it.", f"{sha[:7]} {p}")
    # added lines scan
    rc, diff, _ = sh(["git", "show", "--format=", "--no-color", "--unified=0", sha])
    cur_file = None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            cur_file = line[6:] if line.startswith("+++ b/") else line[4:]
            continue
        if not line.startswith("+") or line.startswith("+++"):
            continue
        if cur_file and SCAN_EXCLUDE.search(cur_file):
            continue
        text = line[1:]
        for label, pat in SECRET_PATTERNS:
            m = pat.search(text)
            if m and not PLACEHOLDER.search(text) and f"{sha}:SECRET:{cur_file}" not in alerted:
                finding(critical, "SECRET_COMMITTED", f"Possible {label} committed in {cur_file}",
                        "A string matching a credential pattern was added. Treat it as leaked: rotate it now, then remove it from history. "
                        "GitHub push protection covers provider patterns only, so this may have passed it.",
                        f"{sha[:7]} {cur_file}: {redact(m.group(0))}")
                alerted.add(f"{sha}:SECRET:{cur_file}")
                break
    # direct push to default branch (not via merge) is a practice warning, not critical
    if on_default and not is_merge and sha not in (prev.get("seen_default_commits") or []) and not first_run:
        rc, fp, _ = sh(["git", "rev-list", "--first-parent", cur_default])
        if sha in fp.split() and parents.strip():
            finding(warnings, "DIRECT_PUSH_TO_DEFAULT", f"Commit landed on {default_branch} without a pull request",
                    "Direct pushes skip review and leave no PR record.", f"{sha[:7]} \"{subject[:60]}\"")

# ---------------------------------------------------------------- CI (function)
checks.append("CI on default branch not failing")
ci_last = None
st, wf = gh(f"{API}/actions/workflows")
wf_count = (wf or {}).get("total_count", 0) if st == 200 else 0
if wf_count:
    st, runs = gh(f"{API}/actions/runs?branch={default_branch}&per_page=1&status=completed")
    if st == 200 and runs.get("workflow_runs"):
        r = runs["workflow_runs"][0]
        ci_last = r.get("conclusion")
        if ci_last in ("failure", "timed_out", "startup_failure") and prev.get("ci_last_conclusion") != ci_last:
            finding(critical, "CI_FAILING_ON_DEFAULT", f"CI is {ci_last} on {default_branch}",
                    f"Workflow '{r.get('name')}' finished {ci_last} for {r.get('head_sha', '')[:7]}.", r.get("html_url", ""))
else:
    limitations.append("no GitHub Actions workflows exist, so no CI signal")

# ---------------------------------------------------------------- open PRs
checks.append("open pull requests: conflicts, external changes to workflows")
st, prs = gh(f"{API}/pulls?state=open&per_page=50")
open_prs = []
if st == 200 and isinstance(prs, list):
    for p in prs:
        open_prs.append(p["number"])
        st2, full = gh(f"{API}/pulls/{p['number']}")
        if st2 == 200 and full.get("mergeable_state") == "dirty":
            finding(warnings, "PR_CONFLICT", f"PR #{p['number']} has merge conflicts", full.get("title", ""), full.get("html_url", ""))
        head_repo = (p.get("head") or {}).get("repo") or {}
        if head_repo.get("full_name") and head_repo["full_name"].lower() != owner_repo.lower():
            st3, files = gh(f"{API}/pulls/{p['number']}/files?per_page=100")
            touched = [f["filename"] for f in files] if st3 == 200 and isinstance(files, list) else []
            if any(f.startswith(".github/") for f in touched) and f"pr{p['number']}" not in alerted:
                finding(critical, "EXTERNAL_PR_TOUCHES_WORKFLOWS", f"External PR #{p['number']} changes .github/",
                        "A pull request from a fork modifies workflow or repo-config files. Do not run or merge without reading every line.",
                        f"{p.get('user', {}).get('login')} -> {', '.join(t for t in touched if t.startswith('.github/'))[:200]}")
                alerted.add(f"pr{p['number']}")

# ---------------------------------------------------------------- primary file (function)
checks.append("primary source file present and non-empty on default branch")
primary = args.primary or prev.get("primary_file") or "stillwater.jsx"
if cur_default:
    rc, size, _ = sh(["git", "cat-file", "-s", f"{cur_default}:{primary}"])
    if rc != 0:
        finding(critical, "PRIMARY_FILE_MISSING", f"{primary} is missing from {default_branch}", "The application file is gone from the default branch.", cur_default[:7])
    elif int(size.strip() or 0) == 0:
        finding(critical, "PRIMARY_FILE_EMPTY", f"{primary} is empty on {default_branch}", "The application file has no content.", cur_default[:7])
    else:
        have = lambda t: bool(subprocess.run(["bash", "-lc", f"command -v {t}"], capture_output=True, text=True).stdout.strip())
        if have("esbuild"):
            rc, out, err = sh(["bash", "-lc", f"git show {cur_default}:{primary} | esbuild --loader=jsx --log-level=error > /dev/null"])
            if rc != 0:
                finding(critical, "PARSE_FAILURE_ON_DEFAULT", f"{primary} does not parse on {default_branch}", err.strip()[:300], cur_default[:7])
        elif have("tsc"):
            import tempfile
            with tempfile.TemporaryDirectory() as td:
                tmp = os.path.join(td, "check.jsx")
                open(tmp, "w").write(sh(["git", "show", f"{cur_default}:{primary}"])[1])
                rc, out, err = sh(["tsc", "--noEmit", "--allowJs", "--jsx", "preserve", "--skipLibCheck", "--target", "es2020",
                                   "--module", "esnext", "--moduleResolution", "bundler", tmp])
            if rc != 0:
                finding(critical, "PARSE_FAILURE_ON_DEFAULT", f"{primary} does not parse on {default_branch}", (out + err).strip()[:300], cur_default[:7])
        else:
            limitations.append("neither esbuild nor tsc is installed here, so the JSX parse check is skipped; CI covers it on every push")

limitations.append("collaborators, deploy keys and webhooks are not readable through this proxy, so changes to them cannot be detected")

# ---------------------------------------------------------------- persistent conditions: alert on transition only
checks.append("persistent conditions alert once, not every hour")
CONDITION_CODES = {"PRIMARY_FILE_MISSING", "PRIMARY_FILE_EMPTY", "PARSE_FAILURE_ON_DEFAULT", "DEFAULT_BRANCH_MISSING",
                   "REPO_ARCHIVED", "REPO_DISABLED", "REPO_RENAMED", "REPO_UNREACHABLE", "CI_FAILING_ON_DEFAULT"}
prev_active = set(prev.get("active_conditions") or [])
active_now = set()
still_critical = []
for f in critical:
    if f["code"] in CONDITION_CODES:
        key = f"{f['code']}:{f['title']}"
        active_now.add(key)
        if key in prev_active:
            f = dict(f, severity="info", detail=f["detail"] + " (still active; alerted earlier)")
            info.append(f)
            continue
    still_critical.append(f)
critical = still_critical
cleared = sorted(prev_active - active_now)
for key in cleared:
    finding(info, "CONDITION_CLEARED", f"Cleared: {key.split(':', 1)[1]}", "A previously alerted condition is no longer present.", key)

# ---------------------------------------------------------------- state out
state = {
    "version": 1, "checked_at": NOW, "repo": owner_repo, "default_branch": default_branch, "default_sha": cur_default,
    "visibility": visibility or prev.get("visibility"), "archived": bool(meta.get("archived")) if meta else prev.get("archived", False),
    "protected": protected, "classic_protection": classic, "rule_types": rule_types,
    "security": sec_flat or prev.get("security", {}), "branches": branches or prev_branches,
    "known_authors": sorted(known_authors), "alerted_commits": sorted(alerted)[-1000:],
    "ci_last_conclusion": ci_last, "workflows": wf_count, "open_prs": open_prs, "primary_file": primary,
    "seen_default_commits": sorted(default_reach)[-2000:],
    "active_conditions": sorted(active_now),
    "last_result": {"critical": len(critical), "warnings": len(warnings), "errors": len(errors)},
    "last_critical": len(critical), "last_warnings": len(warnings), "last_errors": len(errors),
    "checks_count": len(checks), "active_count": len(active_now),
    "pending_warnings": warnings[-50:],
}
if args.out_state:
    json.dump(state, open(args.out_state, "w"), indent=1)

json.dump({"checked_at": NOW, "repo": owner_repo, "first_run": first_run, "critical": critical, "warnings": warnings,
           "info": info, "errors": errors, "checks_run": checks, "limitations": limitations,
           "new_commits_scanned": len(new_commits)}, sys.stdout, indent=1)
print()
sys.exit(0)
