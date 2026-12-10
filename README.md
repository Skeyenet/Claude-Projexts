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
| `scripts/git-daily-markdown.py` | Renders the daily executive report as Markdown from those datasets; keeps the lesson sequence and score history. No model involved. |
| `.github/workflows/daily-report.yml` | After every merge to `main` and weekly on Monday: runs the three collector scripts and the renderer, writes the report to the run summary and keeps it as a 90-day artifact. |
| `scripts/git-sentinel.py` | Critical-only watch: history rewrites, protection or security features removed, secrets or sensitive files committed, unknown authors, parse failures. |
| `.github/workflows/ci.yml` | On every push and pull request: secret scan, JSX parse check, script syntax check. |
| `.github/workflows/sentinel.yml` | On every push to `main` and every 6 hours: runs the sentinel, opens an issue labelled `sentinel-critical` per new finding, fails the run. |
| `scripts/sentinel-alert.sh` | Issue-opening step used by the sentinel workflow. Withholds details for secret findings because the repository is public. |

## Run it

There is intentionally no build. Drop `stillwater.jsx` into a Vite React app as `src/App.jsx` (the component is the default export) and view at 390px width. To confirm the file still parses without any project setup:

```bash
npx -y esbuild stillwater.jsx --log-level=error > /dev/null && echo PARSE_OK
```

## Watching

Three layers, all inside GitHub and all free on a public repository. Every push and pull request runs `ci.yml` (secret scan, parse check, script syntax). On every push to `main`, and every 6 hours as a floor, `sentinel.yml` runs `scripts/git-sentinel.py` against the previous run's state and reports only what is critical: history rewrites, protection or ruleset removed, security features turned off, secrets or sensitive files, unknown authors, a default branch that no longer parses. A critical finding opens one issue and fails the run; a quiet run writes a job summary and nothing else. After every merge to `main`, and on Monday mornings, `daily-report.yml` collects repository facts, scores them on the seven-dimension rubric in `scripts/git-coach.py`, picks the next lesson from the curriculum and renders the executive report; read it under Actions, Repo report, latest run, Summary. Scheduled workflows run only from the default branch; GitHub throttles them on public repositories (expect hours of delay) and pauses them after 60 days without repository activity. Dependabot keeps the workflow actions current with a weekly PR, which also resets that clock.

## Working rules

- Every change lands through a pull request from a short-lived branch; nothing is committed to `main` directly, including uploads through the GitHub web UI.
- Keep the single-file, react-only invariant for `stillwater.jsx`. Do not reformat lines you did not change.
- Commit messages: imperative subject under 72 characters, a body that says why, and the session trailer when a Claude Code session authored the change.

## Provenance

`stillwater.jsx` was generated with Claude and uploaded through the GitHub web uploader on 2026-03-12 (commit af0be7f). The originating conversation or artifact link was not recorded; add it here if it is still available.

## Changes

`CHANGELOG.md` lists what changed per version. Every PR that changes behaviour adds a line under Unreleased; a release moves that block under a version heading and tags it.

## License

MIT. See `LICENSE`.
