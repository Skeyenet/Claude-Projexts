#!/usr/bin/env python3
"""Turn the collector's report.json into dashboard dataset files.

Usage: scripts/git-daily-datasets.py <report.json> <out_dir>
Each output is JSON of the form {"rows": [...], "meta": [...]} .
"""
import json, sys, os, datetime as dt
from collections import Counter

src, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
r = json.load(open(src))
gen = r["generated_at"]
code = open(__file__).read()
def meta(extra=None):
    m = [{"label": "Generated", "value": gen},
         {"label": "Input", "value": "report.json from scripts/git-daily-report.sh (git + GitHub REST API)"},
         {"label": "git-daily-datasets.py", "value": code, "type": "code", "lang": "python"}]
    return m + (extra or [])
def write(name, rows, extra=None):
    json.dump({"rows": rows, "meta": meta(extra)}, open(os.path.join(out, name + ".json"), "w"), indent=1)

v, f, m = r["velocity"], r["flags"], r["repo_meta"]
clones, views = r["traffic"]["clones"], r["traffic"]["views"]
loc = sum(x["lines"] for x in r["files"])
created = dt.date.fromisoformat(m["created_at"][:10])
today = dt.date.fromisoformat(r["report_date"])
remote_total = len(r["branches"]["remote"])

# ---- summary (one row of KPIs) --------------------------------------------
write("summary", [{
    "report_date": r["report_date"], "repo": r["repo"], "default_branch": r["default_branch"],
    "repo_age_days": (today - created).days,
    "commits_total": v["total"], "commits_24h": v["last_24h"], "commits_7d": v["last_7d"], "commits_30d": v["last_30d"],
    "days_since_last_push": v["days_since_last_push"],
    "lines_added_30d": r["churn_30d"]["added"], "lines_deleted_30d": r["churn_30d"]["deleted"],
    "prs_open": f["pr_open"], "prs_merged": f["pr_merged"], "prs_total": len(r["pull_requests"]),
    "issues_open": f["issues_open"], "issues_total": len(r["issues"]),
    "branches_remote": remote_total, "branches_stale_merged": f["stale_merged_branches"],
    "branches_unmerged": len(r["branches"]["unmerged"]),
    "ci_workflows": r["ci"]["workflows"]["total"], "ci_runs_total": r["ci"]["runs"]["total"],
    "default_branch_protected": f["default_branch_protected"], "dependabot": r["security"]["dependabot"],
    "releases": r["releases"], "tags": len(r["tags"]),
    "contributors": len(r["contributors"]), "stars": m["stargazers_count"], "forks": m["forks_count"],
    "clones_14d": clones["count"], "cloners_14d": clones["uniques"], "views_14d": views["count"], "visitors_14d": views["uniques"],
    "tracked_files": len(r["files"]), "lines_of_code": loc, "visibility": m["visibility"],
    "dirty_files_local": r["working_tree"]["dirty_files"], "stashes_local": r["working_tree"]["stashes"],
}])

# ---- commits ------------------------------------------------------------------
write("commits", [{"short": c["short"], "author": c["author"], "date": c["date"][:10], "time": c["date"],
                   "subject": c["subject"], "merge": c["merge"]} for c in r["commits"]])

# ---- commits per month since creation ------------------------------------
by_month = Counter(c["date"][:7] for c in r["commits"])
months, cur = [], created.replace(day=1)
while cur <= today:
    months.append(cur.strftime("%Y-%m")); cur = (cur.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
write("commits_monthly", [{"month": mo + "-01", "label": dt.date.fromisoformat(mo + "-01").strftime("%b %y"), "commits": by_month.get(mo, 0)} for mo in months])

# ---- branches ----------------------------------------------------------------
merged = {b.replace("origin/", "") for b in r["branches"]["merged_unpruned"]}
rows = []
for b in r["branches"]["remote"]:
    state = "default" if b["name"] == r["default_branch"] else ("merged, not deleted" if b["name"] in merged else "active / unmerged")
    rows.append({"branch": b["name"], "where": "remote", "sha": b["sha"], "state": state, "protected": b["protected"]})
for b in r["branches"]["local"]:
    rows.append({"branch": b["name"], "where": "local", "sha": b["sha"],
                 "state": ("tracks " + b["upstream"]) if b["upstream"] else "no upstream (unpushed)", "protected": False})
write("branches", rows)

# ---- pull requests / issues ---------------------------------------------------
def age(a, b):
    return round((dt.datetime.fromisoformat(b.replace("Z", "+00:00")) - dt.datetime.fromisoformat(a.replace("Z", "+00:00"))).total_seconds() / 3600, 1)
write("pull_requests", [{"number": p["number"], "title": p["title"], "author": p["user"],
    "status": "merged" if p["merged_at"] else p["state"], "head": p["head"], "base": p["base"],
    "opened": p["created_at"][:10], "closed": (p["merged_at"] or p["closed_at"] or "")[:10],
    "hours_to_close": age(p["created_at"], p["merged_at"] or p["closed_at"]) if (p["merged_at"] or p["closed_at"]) else None,
    "url": p["html_url"]} for p in r["pull_requests"]])
write("issues", [{"number": i["number"], "title": i["title"], "state": i["state"], "opened": i["created_at"][:10]} for i in r["issues"]])

# ---- traffic (14 days) ---------------------------------------------------------
days = {}
for x in clones.get("clones", []): days.setdefault(x["timestamp"][:10], {}).update(clones=x["count"], cloners=x["uniques"])
for x in views.get("views", []): days.setdefault(x["timestamp"][:10], {}).update(views=x["count"], visitors=x["uniques"])
write("traffic", [{"date": d, "clones": o.get("clones", 0), "cloners": o.get("cloners", 0), "views": o.get("views", 0), "visitors": o.get("visitors", 0)} for d, o in sorted(days.items())])

# ---- files & contributors ------------------------------------------------------
write("files", [{"path": x["path"], "lines": x["lines"]} for x in sorted(r["files"], key=lambda x: -x["lines"])])
write("contributors", r["contributors"])

# ---- health scorecard --------------------------------------------------------------
H = []
def add(control, status, finding, action): H.append({"control": control, "status": status, "finding": finding, "action": action})
add("Branch protection", "ok" if f["default_branch_protected"] else "critical",
    f'{r["default_branch"]} is {"protected" if f["default_branch_protected"] else "unprotected: direct pushes and force-pushes allowed"}',
    "" if f["default_branch_protected"] else f'Protect {r["default_branch"]}: require PR, block force-push')
add("Continuous integration", "ok" if f["has_ci"] else "critical",
    f'{r["ci"]["workflows"]["total"]} workflow(s), {r["ci"]["runs"]["total"]} run(s)',
    "" if f["has_ci"] else "Add a GitHub Actions workflow (lint + build on PR)")
add("Dependency alerts", "ok" if r["security"]["dependabot"] == "enabled" else "warn",
    "Dependabot " + ("enabled" if r["security"]["dependabot"] == "enabled" else "disabled or not readable"),
    "" if r["security"]["dependabot"] == "enabled" else "Enable Dependabot alerts in Settings, Security")
add("Commit velocity", "ok" if v["days_since_last_push"] <= 30 else "warn",
    f'{v["days_since_last_push"]} days since last push; {v["last_30d"]} commits in 30 days',
    "" if v["days_since_last_push"] <= 30 else "Repository is dormant: decide to resume, archive, or mark as prototype")
add("Branch hygiene", "ok" if f["stale_merged_branches"] == 0 else "warn",
    f'{f["stale_merged_branches"]} merged branch(es) not deleted; {len(r["branches"]["unmerged"])} unmerged',
    "" if f["stale_merged_branches"] == 0 else "Delete merged branches; enable auto-delete head branches")
add("Pull requests", "ok" if f["pr_open"] == 0 else "warn", f'{f["pr_open"]} open, {f["pr_merged"]} merged all-time', "" if f["pr_open"] == 0 else "Review open PRs")
add("Issues", "ok" if f["issues_open"] == 0 else "warn", f'{f["issues_open"]} open', "")
add("Releases and tags", "ok" if (r["releases"] or r["tags"]) else "warn", f'{r["releases"]} releases, {len(r["tags"])} tags',
    "" if (r["releases"] or r["tags"]) else "Tag a baseline (v0.1.0) so changes are traceable")
readme = next((x["lines"] for x in r["files"] if x["path"].lower().startswith("readme")), 0)
add("Documentation", "ok" if readme > 0 else "warn", f'README has {readme} lines; CLAUDE.md present' if any(x["path"] == "CLAUDE.md" for x in r["files"]) else f'README has {readme} lines',
    "" if readme > 0 else "Write a README: purpose, how to run, status")
add("Bus factor", "ok" if len(r["contributors"]) > 1 else "warn", f'{len(r["contributors"])} contributor(s)', "" if len(r["contributors"]) > 1 else "Single contributor")
write("health", H)
print("wrote", len(os.listdir(out)), "datasets to", out)
