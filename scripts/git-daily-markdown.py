#!/usr/bin/env python3
"""Render the daily executive report as Markdown from the dataset files.

Usage: scripts/git-daily-markdown.py <datasets_dir> <state.json> <out.md>

Deterministic: no model, no network. The state file keeps the lesson sequence
and the score history between runs; it is created when missing.
"""
import json, os, sys, datetime as dt

ds, state_path, out_path = sys.argv[1], sys.argv[2], sys.argv[3]

def load(name):
    with open(os.path.join(ds, name)) as f:
        return json.load(f)

summary = load("summary.json")["rows"][0]
health = load("health.json")["rows"]
brief = load("coach_brief.json")
dims = brief["dimensions"]
ev = brief.get("evidence", {})
curriculum = brief["curriculum"]
date = brief["report_date"]
score = brief["overall_score"]
weakest = brief["weakest_dimension"]
now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

# ---- state -----------------------------------------------------------------
state = {"delivered": [], "history": [], "last_date": None, "last_lesson": None}
if os.path.exists(state_path):
    try:
        with open(state_path) as f:
            state.update(json.load(f))
    except (OSError, ValueError):
        pass
prev_entries = [h for h in state["history"] if h.get("date") != date]
prev = prev_entries[-1] if prev_entries else None

# ---- lesson -------------------------------------------------------------------
def pick_lesson():
    if state["last_date"] == date and state["last_lesson"]:
        return next((l for l in curriculum if l["id"] == state["last_lesson"]), None), False
    delivered = set(state["delivered"])
    if len(delivered) >= len(curriculum):
        delivered = set()
    pool = [l for l in sorted(curriculum, key=lambda l: l["id"]) if l["id"] not in delivered]
    same = [l for l in pool if l["dimension"] == weakest]
    return (same or pool or [None])[0], True

lesson, is_new = pick_lesson()
if lesson and is_new:
    if len(set(state["delivered"])) >= len(curriculum):
        state["delivered"] = []
    state["delivered"].append(lesson["id"])
    state["last_lesson"] = lesson["id"]
state["last_date"] = date
state["history"] = prev_entries + [{"date": date, "score": score, "weakest": weakest}]
state["history"] = state["history"][-60:]

# ---- helpers ------------------------------------------------------------------
STATUS = {"critical": "🔴 critical", "warn": "🟡 warn", "ok": "🟢 ok", "info": "⚪ info"}
def bar(v, width=10):
    n = max(0, min(width, round(v / 100 * width)))
    return "█" * n + "░" * (width - n)
def esc(s):
    return str(s).replace("|", "\\|").replace("\n", " ")
def delta(cur, old):
    if old is None:
        return "first entry"
    d = round(cur - old, 1)
    return f"{'+' if d >= 0 else ''}{d} vs {prev['date']}"

# ---- doing wrong, from evidence only ----------------------------------------------
wrong = []
settings = ev.get("settings", {}) or {}
security = ev.get("security", {}) or {}
if not summary.get("default_branch_protected"):
    wrong.append(("high", f"`{summary['default_branch']}` has no ruleset and no classic protection", "any token with write access can push, force-push or delete it", "Settings, Rules, Rulesets, New branch ruleset: require a pull request, block force pushes, restrict deletions"))
for line in ev.get("direct_pushes_to_default", []) or []:
    wrong.append(("high", f"Direct push to the default branch: `{esc(line)}`", "arrived without a pull request, so nobody read the diff before it became history", "Work on a branch and merge through a PR; the ruleset above makes this the only path"))
for pr in ev.get("pull_requests", []) or []:
    if pr.get("merged_at") and pr.get("created_at"):
        t0 = dt.datetime.fromisoformat(pr["created_at"].replace("Z", "+00:00"))
        t1 = dt.datetime.fromisoformat(pr["merged_at"].replace("Z", "+00:00"))
        mins = round((t1 - t0).total_seconds() / 60, 1)
        if mins < 10:
            wrong.append(("high", f"PR #{pr['number']} merged {mins} minutes after opening", "a merge that fast is a click, not a review", "Read the full diff for at least ten minutes and leave one comment saying what you checked before merging"))
if settings and sum(bool(settings.get(k)) for k in ("allow_squash_merge", "allow_merge_commit", "allow_rebase_merge")) > 1:
    wrong.append(("medium", "All merge methods are enabled", "history will mix squash commits with merge bubbles depending on which button was pressed", "Settings, General, Pull Requests: keep squash only"))
if settings and settings.get("delete_branch_on_merge") is False:
    wrong.append(("medium", "Automatically delete head branches is off", f"{summary.get('branches_stale_merged', 0)} merged branch(es) still exist", "Settings, General, Pull Requests: turn it on, then delete the merged branches listed below"))
for b in ev.get("stale_merged_branches", []) or []:
    wrong.append(("low", f"Merged branch not deleted: `{esc(b)}`", "dead branches hide which work is live", "Delete it from the Branches page"))
for b in ev.get("unmerged_old_branches", []) or []:
    wrong.append(("low", f"Old unmerged branch: `{esc(b)}`", "work that is neither merged nor abandoned", "Open a PR or delete it"))
for g in ev.get("claude_code_setup_gaps", []) or []:
    wrong.append(("medium", f"Claude Code setup: {esc(g)}", "every session reads these files and follows them literally", "Fix the referenced file on a branch and merge it through a PR"))
if security.get("dependabot_security_updates") == "disabled":
    wrong.append(("medium", "Dependabot security updates are off", "the repository has no automatic fix path for vulnerable dependencies", "Settings, Code security: enable Dependabot alerts and security updates"))
if security.get("secret_scanning_non_provider_patterns") == "disabled":
    wrong.append(("low", "Secret scanning covers provider tokens only", "generic passwords and keys are not caught", "Settings, Code security: enable non-provider patterns and validity checks"))
if settings and settings.get("license") is None:
    wrong.append(("low", "No license file", "a public repository without a license is all-rights-reserved by default but reads as ambiguous", "Add a LICENSE through a PR, or make the repository private"))
if settings and not settings.get("description"):
    wrong.append(("low", "Empty repository description", "the About box is the first thing a visitor reads", "Repository page, gear icon beside About"))
if summary.get("tags", 0) == 0:
    wrong.append(("low", "No tag or release", "the state that has been public for months has no name but a SHA", "Releases, Draft a new release, create a tag on the default branch"))
agent_items = []
for c in ev.get("commits_last_7d", []) or []:
    if c.get("message_issues"):
        agent_items.append(("low", f"Commit {c['sha']}: {', '.join(c['message_issues'])}", f"subject: {esc(c['subject'])}", "Instruction fix: add a commit-message rule to CLAUDE.md"))
    if c.get("lines_changed", 0) > 400:
        agent_items.append(("low", f"Commit {c['sha']} changed {c['lines_changed']} lines", "one undifferentiated diff is hard to review or bisect", "Instruction fix: ask Claude Code for one concern per commit"))
sev_rank = {"high": 0, "medium": 1, "low": 2}
wrong.sort(key=lambda w: sev_rank[w[0]])
wrong = wrong[:8] + agent_items[:3]

# ---- watch-outs -------------------------------------------------------------------
watch = []
if summary.get("days_since_last_push", 0) > 90:
    watch.append(f"The default branch has not moved for {summary['days_since_last_push']} days. GitHub disables scheduled workflows in a public repository after 60 days without activity; this report and the sentinel stop silently unless something lands.")
if (summary.get("clones_14d") or 0) > 0 and (summary.get("views_14d") or 0) == 0:
    watch.append(f"{summary['clones_14d']} clones from {summary.get('cloners_14d', 0)} sources in 14 days with zero page views: machines mirroring a public repository, not readers. Anything in the history is already copied.")
if summary.get("prs_open", 0) > 0:
    watch.append(f"{summary['prs_open']} pull request(s) open. An unmerged PR is a decision not taken; review and merge, or close with a reason.")
if summary.get("dirty_files_local", 0) or summary.get("stashes_local", 0):
    watch.append("The checkout that produced this report has uncommitted changes or stashes.")
if summary.get("clones_14d") is None:
    watch.append("Traffic (clones, views) is not readable with the token this run used; GitHub shows it under Insights, Traffic.")
if not security:
    watch.append("Secret scanning and Dependabot settings are not readable with this token, so the security score counts them as off; check Settings, Code security.")
if summary.get("visibility") == "public" and settings.get("license") is None:
    watch.append("Public with no license: anyone may read, and the law, not you, decides what they may do with it.")
if not watch:
    watch.append("Nothing beyond the items above.")

# ---- render ---------------------------------------------------------------------
L = []
L.append(f"# Git daily report: {summary['repo']}, {date}")
L.append("")
L.append(f"**Headline.** {summary['commits_24h']} / {summary['commits_7d']} / {summary['commits_30d']} commits in 24h / 7d / 30d across all branches; "
         f"`{summary['default_branch']}` last moved {summary['days_since_last_push']} days ago; "
         f"{summary['prs_open']} PR open, {summary['issues_open']} issues open; default branch "
         f"{'protected' if summary.get('default_branch_protected') else '**unprotected**'}; repository {summary.get('visibility')}.")
L.append("")
L.append(f"**Score {score}/100** ({delta(score, prev['score'] if prev else None)}). Weakest dimension: `{weakest}`.")
L.append("")
L.append("## Health")
L.append("")
L.append("| Control | Status | Finding | Action |")
L.append("|---|---|---|---|")
order = {"critical": 0, "warn": 1, "info": 2, "ok": 3}
for h in sorted(health, key=lambda h: order.get(h["status"], 9)):
    L.append(f"| {esc(h['control'])} | {STATUS.get(h['status'], h['status'])} | {esc(h['finding'])} | {esc(h.get('action') or '')} |")
L.append("")
L.append("## Rubric")
L.append("")
L.append("| Dimension | Weight | Score | Gap | Top fix |")
L.append("|---|---|---|---|---|")
for d in sorted(dims, key=lambda d: -d["gap"]):
    L.append(f"| {d['dimension']} | {d['weight']} | `{bar(d['score'])}` {d['score']} | {d['gap']} | {esc(d['top_fix'])} |")
L.append("")
L.append("Gap is weight × (100 − score) / 100: the points the dimension costs the overall score.")
L.append("")
L.append("## What you are doing wrong, with evidence")
L.append("")
if wrong:
    L.append("| Severity | What | Evidence | Fix |")
    L.append("|---|---|---|---|")
    for s, w, e, f in wrong:
        L.append(f"| {s} | {esc(w)} | {esc(e)} | {esc(f)} |")
else:
    L.append("Nothing found by the rules in this renderer.")
L.append("")
L.append("## Lesson of the day")
L.append("")
if lesson:
    L.append(f"**{lesson['id']}: {lesson['title']}** ({lesson['dimension']})")
    L.append("")
    L.append(lesson["summary"])
    L.append("")
    L.append(f"**Do this:** {lesson['action']}")
    L.append("")
    L.append(f"*Analogy:* {lesson.get('analogy', '')}")
    L.append("")
    L.append(f"Delivered so far: {', '.join(state['delivered'])} of {len(curriculum)}.")
else:
    L.append("No lesson available.")
L.append("")
L.append("## Watch-outs")
L.append("")
for w in watch:
    L.append(f"- {w}")
L.append("")
L.append("## Trend")
L.append("")
L.append("| Date | Score | Weakest |")
L.append("|---|---|---|")
for h in state["history"][-7:]:
    L.append(f"| {h['date']} | {h['score']} | {h.get('weakest', '')} |")
L.append("")
L.append(f"Generated {now} by `scripts/git-daily-markdown.py` from `scripts/git-daily-report.sh`, `git-daily-datasets.py` and `git-coach.py`. No model involved; every number comes from git or the GitHub API.")

os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
with open(out_path, "w") as f:
    f.write("\n".join(L) + "\n")
os.makedirs(os.path.dirname(os.path.abspath(state_path)) or ".", exist_ok=True)
with open(state_path, "w") as f:
    json.dump(state, f, indent=1)
print(f"wrote {out_path} ({len(L)} lines); lesson {lesson['id'] if lesson else None}; state {state_path}")
