#!/usr/bin/env python3
"""PreToolUse hook for Bash: refuse pushes to the default branch and any force-push.

Claude Code pipes the pending tool call as JSON on stdin. Exit 2 blocks the
command and shows the message to the model; exit 0 lets it run. The ruleset on
GitHub already rejects these pushes; this hook stops them before a network call
and before a retry loop burns tokens on a push that cannot succeed.

Only shell segments that start with "git push" are judged, so prose inside a
heredoc or a commit message that mentions pushing is not a false positive.
"""
import json
import re
import sys

try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(0)

cmd = (data.get("tool_input") or {}).get("command") or ""
if "git push" not in cmd:
    sys.exit(0)

segments = []
for line in cmd.splitlines():
    for seg in re.split(r"&&|\|\||;|\|", line):
        seg = seg.strip()
        seg = re.sub(r"^(?:cd\s+\S+\s+)?", "", seg)
        if re.match(r"git\s+push\b", seg):
            segments.append(seg)

reasons = []
for seg in segments:
    if re.search(r"\s(--force|-f|--force-with-lease)(\s|$)", seg):
        reasons.append("force-push is blocked (the main ruleset rejects it anyway)")
    if re.search(r"\s(?:HEAD:|refs/heads/)?main(\s|$)", seg) or re.search(r"\s\S+:(?:refs/heads/)?main(\s|$)", seg):
        reasons.append("pushing to main is blocked: every change lands through a pull request from a claude/<topic> branch")
    if re.search(r"\s--delete(\s|$)", seg) or re.search(r"\s:\S+", seg):
        reasons.append("deleting remote branches is blocked: GitHub deletes merged heads automatically")

if reasons:
    sys.stderr.write("Blocked by .claude/hooks/block-push-main.py: " + "; ".join(sorted(set(reasons))) + ".\n")
    sys.exit(2)
sys.exit(0)
