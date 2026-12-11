#!/usr/bin/env python3
"""Git and Claude Code practice rubric for the daily coaching report.

Usage: scripts/git-coach.py <report.json> <repo_dir> <out_dir>
Writes:
  <out_dir>/coaching.json   dataset {rows: rubric rows, meta}
  <out_dir>/coach_brief.json  evidence pack and curriculum for the coaching session (not a dashboard dataset)

Scores are deterministic and reproducible; the daily session writes the prose.
"""
import json, os, re, subprocess, sys, datetime as dt

report_path, repo, out = sys.argv[1], sys.argv[2], sys.argv[3]
os.makedirs(out, exist_ok=True)
R = json.load(open(report_path))
gen = R["generated_at"]
today = dt.date.fromisoformat(R["report_date"])
m = R["repo_meta"]
default_branch = R["default_branch"]

def git(*a):
    return subprocess.run(["git", *a], cwd=repo, capture_output=True, text=True).stdout

# ------------------------------------------------------------------ commit facts
GENERIC_SUBJECTS = {"initial commit", "add files via upload", "update readme.md", "create readme.md", "update", "fix", "wip", "changes", "misc", "stuff", "test", "tmp", "cleanup", "fixes"}
GENERIC_FIRST = {"update", "updates", "updated", "fix", "fixes", "fixed", "wip", "misc", "changes", "stuff", "tmp", "test"}
commits = []
raw = git("log", "--all", "--no-merges", "--format=%H%x1f%an%x1f%ae%x1f%aI%x1f%G?%x1f%s%x1f%b%x1e")
for rec in raw.split("\x1e"):
    rec = rec.strip("\n")
    if not rec.strip():
        continue
    sha, an, ae, date, sig, subj, body = (rec.split("\x1f") + [""] * 7)[:7]
    stat = git("show", "--format=", "--numstat", sha)
    changed = sum(int(x) for line in stat.splitlines() for x in line.split("\t")[:2] if x.isdigit())
    first = (subj.split() or [""])[0]
    issues = []
    if not (10 <= len(subj) <= 72): issues.append("subject length")
    if subj.lower() in GENERIC_SUBJECTS or first.lower() in GENERIC_FIRST: issues.append("generic subject")
    if first and first[0].islower(): issues.append("lowercase subject")
    if subj.endswith("."): issues.append("trailing period")
    if first.lower().endswith(("ed", "ing")) and first.lower() not in ("add", "build"): issues.append("not imperative")
    if changed > 100 and not body.strip(): issues.append("no body for a large change")
    score = 100
    for i in issues:
        score -= {"subject length": 20, "generic subject": 40, "lowercase subject": 10, "trailing period": 5, "not imperative": 20, "no body for a large change": 25}[i]
    size_score = 100 if changed <= 200 else 75 if changed <= 400 else 50 if changed <= 800 else 10
    on_default = subprocess.run(["git", "merge-base", "--is-ancestor", sha, f"origin/{default_branch}"], cwd=repo).returncode == 0
    commits.append({"sha": sha[:7], "author": an, "email": ae, "date": date[:10], "signed": sig in ("G", "U", "E", "X", "Y", "R"),
                    "subject": subj, "lines_changed": changed, "message_score": max(0, score), "message_issues": issues,
                    "size_score": size_score, "on_default": on_default, "has_body": bool(body.strip())})
# signature truth comes from GitHub's verification (local %G? cannot verify SSH signatures without an allowed-signers file)
verified = {}
for b in R["branches"]["remote"][:20]:
    out_ = subprocess.run(["gh", "api", f'repos/{m["full_name"]}/commits?per_page=100&sha={b["name"]}', "--jq", ".[] | [.sha, .commit.verification.verified] | @tsv"],
                          cwd=repo, capture_output=True, text=True).stdout
    for line in out_.splitlines():
        sha_, v = (line.split("\t") + [""])[:2]
        verified[sha_[:7]] = (v == "true")
for c in commits:
    if c["sha"] in verified:
        c["signed"] = verified[c["sha"]]
    c["signed_source"] = "github" if c["sha"] in verified else "local"
nonmerge = commits
recent7 = [c for c in commits if (today - dt.date.fromisoformat(c["date"])).days <= 7]

# default-branch arrival: first-parent non-merge commits (not root) are direct pushes
fp = git("rev-list", "--first-parent", f"origin/{default_branch}").split()
merges = set(git("rev-list", "--merges", f"origin/{default_branch}").split())
root = git("rev-list", "--max-parents=0", f"origin/{default_branch}").split()
# a squash or rebase merge lands as a plain commit, so match first-parent commits to merged PRs
# by merge_commit_sha, or by the "(#N)" suffix GitHub adds to squash subjects when the collector predates that field
merged_prs = [p for p in R["pull_requests"] if p.get("merged_at")]
pr_shas = {p["merge_commit_sha"] for p in merged_prs if p.get("merge_commit_sha")}
pr_numbers = {str(p["number"]) for p in merged_prs}
def landed_via_pr(sha):
    if sha in merges or sha in pr_shas:
        return True
    m = re.search(r"\(#(\d+)\)\s*$", git("show", "-s", "--format=%s", sha).strip())
    return bool(m and m.group(1) in pr_numbers)
direct = [c for c in fp if c not in root and not landed_via_pr(c)]
via_pr = [c for c in fp if c not in root and landed_via_pr(c)]
direct_short = [git("show", "-s", "--format=%h %s", c).strip() for c in direct]

# ------------------------------------------------------------------ dimension scores
D = {}
def dim(key, weight, score, evidence, fix):
    D[key] = {"dimension": key, "weight": weight, "score": max(0, min(100, round(score))), "evidence": evidence, "top_fix": fix}

avg = lambda xs: sum(xs) / len(xs) if xs else 100
dim("commit_messages", 20, avg([c["message_score"] for c in nonmerge]),
    f'{len(nonmerge)} non-merge commits; flagged: ' + ("; ".join(f'{c["sha"]} "{c["subject"][:40]}" ({", ".join(c["message_issues"])})' for c in nonmerge if c["message_issues"]) or "none"),
    "Write imperative, specific subjects under 72 characters and a body explaining why for any change over 100 lines; never commit through the GitHub web upload button")
dim("change_size", 10, avg([c["size_score"] for c in nonmerge]),
    "lines changed per commit: " + ", ".join(f'{c["sha"]}={c["lines_changed"]}' for c in nonmerge),
    "Keep commits under 400 changed lines; split a large drop into logical steps so history is bisectable")
arrivals = len(direct) + len(via_pr)
pr_share = (len(via_pr) / arrivals * 100) if arrivals else 100
prs = R["pull_requests"]
closed_prs = [p for p in prs if p.get("merged_at") or p.get("closed_at")]
def pr_minutes(p):
    a = dt.datetime.fromisoformat(p["created_at"].replace("Z", "+00:00")); b = dt.datetime.fromisoformat((p.get("merged_at") or p.get("closed_at")).replace("Z", "+00:00"))
    return (b - a).total_seconds() / 60
good_prs = [p for p in closed_prs if pr_minutes(p) >= 10]
pr_quality = (len(good_prs) / len(closed_prs) * 100) if closed_prs else 50
protected = R["flags"]["default_branch_protected"]
dim("review_process", 20, 0.4 * pr_share + 0.4 * pr_quality + 20 * (1 if protected else 0),
    f'{len(via_pr)} of {arrivals} arrivals on {default_branch} came through a PR (direct: {"; ".join(direct_short) or "none"}); '
    f'{len(good_prs)} of {len(closed_prs)} closed PRs stayed open 10+ minutes (' + ", ".join(f'#{p["number"]} {pr_minutes(p):.0f} min' for p in closed_prs) + f'); branch protection {"on" if protected else "off"}',
    "Protect the default branch (require a PR), and read every agent PR diff for at least 10 minutes before merging")
stale = R["branches"]["merged_unpruned"]
unmerged_old = []
for b in R["branches"]["unmerged"]:
    d = git("log", "-1", "--format=%cI", b).strip()
    if d and (today - dt.date.fromisoformat(d[:10])).days > 14 and not any(p["state"] == "open" and p["head"] == b.replace("origin/", "") for p in prs):
        unmerged_old.append(b)
dim("branch_hygiene", 10, 100 - 30 * min(2, len(stale)) - (20 if not m.get("delete_branch_on_merge") else 0) - 10 * len(unmerged_old),
    f'{len(stale)} merged-but-undeleted ({", ".join(stale) or "none"}); auto-delete head branches {"on" if m.get("delete_branch_on_merge") else "off"}; {len(unmerged_old)} unmerged branches older than 14 days without a PR',
    "Turn on 'Automatically delete head branches' and delete merged branches now")
sec = m.get("security") or {}
files = {f["path"] for f in R["files"]}
signed_share = (sum(1 for c in nonmerge if c["signed"]) / len(nonmerge)) if nonmerge else 1
sensitive = [f for f in files if re.search(r"(^|/)(\.env|.*\.pem|.*\.key|credentials\.json|id_rsa)$", f)]
sec_score = (25 if protected else 0) + (15 if sec.get("secret_scanning_push_protection") == "enabled" else 0) + (10 if sec.get("secret_scanning") == "enabled" else 0) \
    + (10 if sec.get("dependabot_security_updates") == "enabled" else 0) + (10 if ".gitignore" in files else 0) + (15 if R["flags"]["has_ci"] else 0) + 10 * signed_share + (5 if not sensitive else 0)
dim("security", 20, sec_score,
    f'protection {"on" if protected else "off"}; push protection {sec.get("secret_scanning_push_protection")}; secret scanning {sec.get("secret_scanning")}; Dependabot updates {sec.get("dependabot_security_updates")}; .gitignore {"present" if ".gitignore" in files else "absent"}; CI {"present" if R["flags"]["has_ci"] else "absent"}; {signed_share:.0%} of commits signed; sensitive files: {", ".join(sensitive) or "none"}',
    "Protect the default branch and add a CI workflow with a secret scan and a parse check")
readme_lines = next((f["lines"] for f in R["files"] if f["path"].lower().startswith("readme")), 0)
trace = (30 if (R["releases"] or R["tags"]) else 0) + (25 if readme_lines >= 10 else 0) + (10 if m.get("description") else 0) + (5 if m.get("topics") else 0) + (15 if m.get("license") else 0) + (15 if any(f.lower().startswith("changelog") for f in files) else 0)
dim("traceability", 10, trace,
    f'{R["releases"]} releases, {len(R["tags"])} tags; README {readme_lines} lines; description {"set" if m.get("description") else "empty"}; topics {len(m.get("topics") or [])}; license {m.get("license") or "none"}; CHANGELOG {"present" if any(f.lower().startswith("changelog") for f in files) else "absent"}',
    "Tag v0.1.0, write a 10-line README with status and how to run, add a license")
claude_md = os.path.join(repo, "CLAUDE.md")
cc = 0; cc_ev = []
if os.path.exists(claude_md):
    cc += 30; txt = open(claude_md).read()
    remote_branches = {b["name"] for b in R["branches"]["remote"]}
    refs = set(re.findall(r"(?<![.\w/])((?:claude|feature|fix)/[A-Za-z0-9._-]+)", txt))  # a leading dot or slash means a path such as .claude/settings.json, not a branch
    stale_refs = sorted(r for r in refs if r not in remote_branches or r in {s.replace("origin/", "") for s in stale})
    if re.search(r"\bmaster\b", txt) and "master" not in remote_branches: stale_refs.append("master")
    if stale_refs: cc_ev.append("stale branch references in CLAUDE.md: " + ", ".join(stale_refs))
    else: cc += 20
    # a command in a fenced block or a "Before pushing" step counts; prose saying there is no build config does not disqualify it
    if re.search(r"(?m)^\s*(?:\d+\.\s*)?(?:Before pushing:?\s*)?`?(?:npx|npm|pnpm|yarn|vite|pytest|make|python3 -m|bash -n)\b", txt) or re.search(r"```(?:bash|sh)\n", txt): cc += 10
    else: cc_ev.append("CLAUDE.md gives no build, run or test command")
else:
    cc_ev.append("CLAUDE.md missing")
if ".claude/settings.json" in files: cc += 20
else: cc_ev.append(".claude/settings.json absent (no permissions, no hooks)")
if any(f.startswith(".claude/hooks/") for f in files): cc += 15
else: cc_ev.append("no hooks guarding pushes or running checks")
if ".gitignore" in files and "settings.local.json" in open(os.path.join(repo, ".gitignore")).read(): cc += 5
dim("claude_code_setup", 10, cc, "; ".join(cc_ev) or "CLAUDE.md accurate, settings and hooks present",
    "Remove stale branch instructions from CLAUDE.md and add .claude/settings.json with a PreToolUse hook that blocks pushes to the default branch")

overall = round(sum(d["weight"] * d["score"] for d in D.values()) / 100, 1)
lowest = min(D.values(), key=lambda d: d["score"])["dimension"]
# the lesson targets the largest weighted gap, weight x (100 - score): where the most overall points are being lost
weakest = max(D.values(), key=lambda d: d["weight"] * (100 - d["score"]))["dimension"]
rows = [dict(d, weighted=round(d["weight"] * d["score"] / 100, 1), gap=round(d["weight"] * (100 - d["score"]) / 100, 1)) for d in D.values()]
code = open(__file__).read()
json.dump({"rows": rows, "meta": [{"label": "Generated", "value": gen}, {"label": "Overall score", "value": str(overall)},
          {"label": "git-coach.py", "value": code, "type": "code", "lang": "python"}]}, open(os.path.join(out, "coaching.json"), "w"), indent=1)

# ------------------------------------------------------------------ curriculum
CURRICULUM = [
 {"id": "L01", "dimension": "review_process", "title": "Protect main, even alone", "summary": "Branch protection is not about distrusting yourself; it is about forcing every change through a diff view where you read it before it becomes history. With an agent writing most code, the PR page is your only reliable checkpoint. Unprotected main means a mis-typed push, a leaked token or a confused session can rewrite or delete your history with no friction and no trace.", "action": "Settings, Rules, Rulesets, New branch ruleset 'protect-main': target the default branch; enable Restrict deletions, Block force pushes, Require a pull request (0 approvals; you cannot approve your own), Require signed commits. Leave the bypass list empty.", "analogy": "A pilot still runs the pre-flight checklist solo. The list is the discipline, not the co-pilot."},
 {"id": "L02", "dimension": "claude_code_setup", "title": "CLAUDE.md is a contract, not a diary", "summary": "Every Claude Code session reads CLAUDE.md as standing orders. Anything session-specific written there (a branch name, a 'current task') becomes a wrong order the next day. Keep it to durable facts: how to build, run, test, what conventions to follow, what never to do. Put state in the issue or PR, not the contract.", "action": "Delete the 'Git Branches' section's branch-specific instructions from CLAUDE.md and replace with: 'Create a branch per task; open a PR; never push to main.'", "analogy": "A restaurant's recipe book says how to make the dish, not which table ordered it last night."},
 {"id": "L03", "dimension": "security", "title": "CI as the guardrail that never sleeps", "summary": "GitHub Actions runs on every push, which is the only true real-time hook you have. A 20-line workflow that scans for secrets and checks the file parses catches the two failures that matter most for a prototype: leaking a key and shipping a file that no longer loads. Push protection already blocks known provider tokens; CI covers the rest.", "action": "Add .github/workflows/ci.yml running gitleaks and an esbuild parse of stillwater.jsx on push and pull_request.", "analogy": "A smoke detector is cheap, dumb and always on. You do not wait for the fire inspector's annual visit."},
 {"id": "L04", "dimension": "commit_messages", "title": "The subject line is for the person running git bisect", "summary": "A commit subject is read most often by someone scanning fifty of them to find where behavior changed. 'Add files via upload' tells that reader nothing; 'Add Stillwater prototype: home, inbox, learn, settings tabs' tells them everything. Imperative mood, under 72 characters, and a body that says why when the change is large.", "action": "Adopt the convention in CLAUDE.md: imperative subject, 72-character limit, body required over 100 changed lines. Ask Claude Code to follow it; it will.", "analogy": "A newspaper headline is written for the reader skimming the front page, not the journalist who already knows the story."},
 {"id": "L05", "dimension": "claude_code_setup", "title": "Hooks: make the dangerous command impossible", "summary": "Claude Code hooks run your script before or after a tool call. A PreToolUse hook on Bash that exits 2 when the command pushes to main makes the mistake impossible instead of merely discouraged. Hooks are deterministic; instructions in CLAUDE.md are probabilistic. Use hooks for anything you would never want to happen.", "action": "Add .claude/settings.json with a PreToolUse hook on Bash running .claude/hooks/guard-git.py, which blocks git push to main and any force push.", "analogy": "A fuel-pump nozzle that physically does not fit the wrong tank beats a sticker that says 'diesel only'."},
 {"id": "L06", "dimension": "review_process", "title": "The 10-minute review of an agent's PR", "summary": "Merging a PR 97 seconds after opening it means the PR flow produced ceremony and no review. For an agent-authored PR, read in this order: the files list (anything unexpected touched?), the diff of config and scripts (what runs?), then the code. Ask one question of the agent per PR. If you cannot explain the change in two sentences, do not merge it.", "action": "Before merging the next PR, write a two-sentence summary of what it does in the merge commit body. If you cannot, ask Claude Code to explain the diff first.", "analogy": "Signing a contract you did not read is not 'trusting your lawyer'; it is abdicating."},
 {"id": "L07", "dimension": "branch_hygiene", "title": "Auto-delete head branches", "summary": "Every merged branch left behind is a false signal of work in progress and a target for an accidental checkout. GitHub can delete the head branch on merge automatically. Session branches like claude/* multiply fast; let the platform clean up.", "action": "Settings, General, Pull Requests: tick 'Automatically delete head branches'. Then delete claude/add-claude-documentation-qP5x0.", "analogy": "Scaffolding comes down when the building is done. Leaving it up makes the finished building look unfinished."},
 {"id": "L08", "dimension": "security", "title": "Push protection covers less than you think", "summary": "GitHub's push protection, which is on for this repo, blocks known provider token formats (AWS, GitHub, Stripe and others). It does not block a database connection string with a password, a generic API_KEY=... assignment, or a .env file. Non-provider pattern scanning is a separate switch, and a .gitignore is the first line of defense.", "action": "Add a .gitignore with .env, .env.*, *.pem, *.key, node_modules, .claude/settings.local.json. Turn on non-provider patterns under Settings, Code security.", "analogy": "Airport security screens for known weapons; it does not stop you leaving your passport on the tray."},
 {"id": "L09", "dimension": "traceability", "title": "Tag a baseline so change has a reference point", "summary": "Without a tag, 'what changed since the prototype worked' has no answer. A v0.1.0 tag on the current state costs nothing and gives every future diff, bisect and release note an anchor. Tags are also the only history marker that survives branch deletion.", "action": "git tag -a v0.1.0 -m 'Stillwater prototype baseline' && git push origin v0.1.0", "analogy": "A surveyor's benchmark: a fixed point from which every later measurement is taken."},
 {"id": "L10", "dimension": "claude_code_setup", "title": "Tell the agent how to verify its own work", "summary": "An agent that cannot check the file still parses can only hope its edit is correct. The repo deliberately has no build, which is fine, but 'no build' must not mean 'no check'. One dependency-free command (esbuild or tsc --noEmit --allowJs) proves the 1,300-line JSX file still parses in under a second. Put that command in CLAUDE.md and the agent will run it before every commit; put it in CI and it runs on every push.", "action": "Add to CLAUDE.md: 'Verify before committing: npx -y esbuild stillwater.jsx --log-level=error > /dev/null'. Keep the single-file, react-only invariant; no package.json or build tooling unless asked.", "analogy": "A chef who cannot taste the dish cooks by hope."},
 {"id": "L11", "dimension": "change_size", "title": "Small commits are cheaper to understand than to write", "summary": "A 1,299-line commit is unreviewable and unbisectable: if it breaks something, the only revert is everything. Agents will happily produce such drops; your job is to ask for steps. 'Commit after each component' or 'one logical change per commit' is a legitimate instruction to Claude Code.", "action": "Add to CLAUDE.md: 'Commit in logical steps under 400 changed lines; never combine refactors with behavior changes.'", "analogy": "You can find a typo in a paragraph; you cannot find one in a book without a page number."},
 {"id": "L12", "dimension": "security", "title": "The Verified badge proves the key, not the review", "summary": "Every commit in this repo is signature-verified: yours through GitHub's web-flow key, the agent's through the claude account's SSH signing key. That is good and worth enforcing with 'Require signed commits'. But a green badge says a trusted key signed the commit; it says nothing about whether you read the diff. A leaked token with your noreply email would produce an unsigned commit that looks like an honest one unless Vigilant mode is on.", "action": "github.com/settings/keys: enable Vigilant mode ('Flag unsigned commits as unverified'). Add 'Require signed commits' to the main ruleset. Before any local CLI commits, add an SSH signing key and set commit.gpgsign=true.", "analogy": "A notary stamp proves who signed, not that they read the contract."},
 {"id": "L13", "dimension": "review_process", "title": "Squash or merge: pick one and encode it", "summary": "Three merge strategies are enabled. Merge commits preserve the agent's step-by-step history; squash gives one clean commit per PR. For agent-authored PRs with noisy intermediate commits, squash with a curated message usually reads better. Whatever you choose, disable the others so the button cannot surprise you.", "action": "Settings, General, Pull Requests: keep one of squash or merge commit; disable the other two.", "analogy": "A kitchen with three different measuring systems produces inconsistent bread."},
 {"id": "L14", "dimension": "claude_code_setup", "title": "Worktrees for parallel sessions", "summary": "Two Claude Code sessions in the same checkout fight over the index and working tree. git worktree gives each session its own directory on its own branch, sharing one repository. Claude Code can create one for you. This is how you run a bug fix and a feature at the same time without stepping on either.", "action": "Next time you run two tasks, start the second with a worktree (ask Claude Code to use EnterWorktree, or run git worktree add ../projexts-fix fix/branch).", "analogy": "Two cooks, two cutting boards. Same kitchen, no collisions."},
 {"id": "L15", "dimension": "traceability", "title": "A README that states status and intent", "summary": "A public repo with an empty README and no description reads as abandoned. Five lines fix it: what this is, its status (prototype, active, archived), how to run it, and where the design intent lives. Readers, recruiters and your future self all start there.", "action": "Write README.md: one paragraph of purpose, a 'Status: prototype' line, how to run, link to CLAUDE.md. Set the repository description.", "analogy": "A shop with no sign and papered windows is assumed closed, even with the lights on."},
 {"id": "L16", "dimension": "security", "title": "Dependabot before you have dependencies", "summary": "There is no package.json yet, so Dependabot has nothing to scan. Turning it on now costs nothing and means the first dependency you add is covered from day one. Supply-chain compromises in npm are common enough that this is table stakes.", "action": "Settings, Code security: enable Dependabot alerts and security updates.", "analogy": "You buy the smoke detector before you buy the stove."},
 {"id": "L17", "dimension": "commit_messages", "title": "Trailers: machine-readable provenance", "summary": "Co-Authored-By and session-link trailers let a future reader know which commits were agent-written and where the reasoning lives. Keep them in the body, never the subject. Decide which trailers you want and write it down so the agent is consistent.", "action": "Add to CLAUDE.md: 'Agent commits end with Co-Authored-By and a session link trailer; subjects never contain tool names.'", "analogy": "A footnote cites the source without cluttering the sentence."},
 {"id": "L18", "dimension": "traceability", "title": "License: silence means all rights reserved", "summary": "A public repository without a license is not open source; nobody may legally reuse it. If that is your intent, state it. If you want reuse, MIT is the default choice for a prototype. Either way the ambiguity costs you.", "action": "Add LICENSE (MIT) or a line in README stating all rights reserved.", "analogy": "An unmarked door is neither open nor locked; everyone has to guess."},
 {"id": "L19", "dimension": "claude_code_setup", "title": "Permissions in settings.json: pre-approve the safe, forbid the dangerous", "summary": "Claude Code asks permission per tool call unless settings.json allows it. Pre-approving read-only git and gh commands removes friction; denying rm -rf, git push --force and git reset --hard removes a class of accidents. The deny list is the part people forget.", "action": "Add to .claude/settings.json: permissions.allow for git status/log/diff and gh api GET; permissions.deny for git push --force and git reset --hard.", "analogy": "A good key ring: the keys you need in hand, the master key in the safe."},
 {"id": "L20", "dimension": "branch_hygiene", "title": "One branch, one task, one PR", "summary": "A branch named for a session (claude/cool-shannon) says who, not what. A branch named for the task (report/daily-git-dashboard) is self-documenting in every list. Claude Code will use your naming scheme if CLAUDE.md states it.", "action": "Add to CLAUDE.md: 'Branch names: <type>/<short-task>, types feat, fix, docs, chore, report.'", "analogy": "Label the moving boxes by room, not by who packed them."},
]
brief = {
    "generated_at": gen, "report_date": R["report_date"], "overall_score": overall, "weakest_dimension": weakest, "lowest_score_dimension": lowest,
    "dimensions": rows,
    "evidence": {
        "commits_last_7d": recent7, "all_nonmerge_commits": commits, "direct_pushes_to_default": direct_short,
        "pull_requests": [dict(p, minutes_open=round(pr_minutes(p), 1) if (p.get("merged_at") or p.get("closed_at")) else None) for p in prs],
        "stale_merged_branches": stale, "unmerged_old_branches": unmerged_old, "claude_code_setup_gaps": cc_ev,
        "security": sec, "settings": {k: m.get(k) for k in ("delete_branch_on_merge", "allow_squash_merge", "allow_merge_commit", "allow_rebase_merge", "allow_auto_merge", "license", "description", "topics")},
    },
    "curriculum": CURRICULUM,
    "lesson_selection_rule": "Pick the first lesson (in id order) not yet delivered whose dimension equals weakest_dimension, the dimension with the largest weighted gap weight x (100 - score); if none remain for it, the first not yet delivered in id order.",
}
json.dump(brief, open(os.path.join(out, "coach_brief.json"), "w"), indent=1)
print(json.dumps({"overall": overall, "weakest_by_gap": weakest, "lowest_score": lowest, "dimensions": {d["dimension"]: d["score"] for d in rows}}))
