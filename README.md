# Claude-Projexts: Stillwater

**Status:** prototype. The UI file has been frozen since 2026-03-12; the repository is also used for Claude Code and Git tooling experiments. Not production code. Last reviewed 2026-12-02.

Stillwater is a mobile-first React prototype (390px wide, single file) for a mindful notification app. Messages are held and delivered in scheduled batch windows instead of interrupting in real time. Four tabs: Today, Queue, Patterns, Rules.

## Layout

| Path | What it is |
|---|---|
| `stillwater.jsx` | The whole app: fonts, CSS-in-JS, mock data and one default-exported component. No dependencies beyond `react`. |
| `CLAUDE.md` | Architecture map and working rules for Claude Code sessions. Read it before editing the app. |
| `scripts/git-daily-report.sh` | Collects repository facts from git and the GitHub API into one JSON report. |
| `scripts/git-daily-datasets.py` | Turns that report into the datasets behind the daily dashboard. |
| `scripts/git-coach.py` | Scores Git and Claude Code practice on a seven-dimension rubric and emits the coaching brief. |
| `scripts/git-sentinel.py` | Hourly critical-only watch: history rewrites, protection or security features removed, secrets or sensitive files committed, unknown authors, parse failures. |
| `.github/workflows/ci.yml` | On every push and pull request: secret scan, JSX parse check, script syntax check. |

## Run it

There is intentionally no build. Drop `stillwater.jsx` into a Vite React app as `src/App.jsx` (the component is the default export) and view at 390px width. To confirm the file still parses without any project setup:

```bash
npx -y esbuild stillwater.jsx --log-level=error > /dev/null && echo PARSE_OK
```

## Working rules

- Every change lands through a pull request from a short-lived branch; nothing is committed to `main` directly, including uploads through the GitHub web UI.
- Keep the single-file, react-only invariant for `stillwater.jsx`. Do not reformat lines you did not change.
- Commit messages: imperative subject under 72 characters, a body that says why, and the session trailer when a Claude Code session authored the change.

## Provenance

`stillwater.jsx` was generated with Claude and uploaded through the GitHub web uploader on 2026-03-12 (commit af0be7f). The originating conversation or artifact link was not recorded; add it here if it is still available.

## License

No license has been chosen yet. On GitHub that means all rights reserved by default: others may view and fork but not reuse. Pick one deliberately (MIT if reuse is welcome) and replace this paragraph.
