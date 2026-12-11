---
description: Score the repo locally with the same pipeline the Repo report workflow runs
---
Run the report pipeline into a scratch directory and summarise it:

```bash
d=$(mktemp -d) && scripts/git-daily-report.sh "$PWD" > "$d/report.json" && python3 scripts/git-daily-datasets.py "$d/report.json" "$d/datasets" && python3 scripts/git-coach.py "$d/report.json" . "$d/datasets" && python3 scripts/git-daily-markdown.py "$d/datasets" "$d/state.json" "$d/REPORT.md" && cat "$d/REPORT.md"
```

Report the overall score, the seven dimension scores with their evidence, and the doing-wrong list, as a compact table. Flag anything that looks like a scorer bug rather than a real finding.
