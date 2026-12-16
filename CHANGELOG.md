# Changelog

All notable changes to this repository. Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow [Semantic Versioning](https://semver.org/). Every pull request that changes behaviour adds a line under Unreleased. A release moves that block under a version heading, tags it and publishes a GitHub release with the same text.

## [Unreleased]

### Changed
- Sentinel no longer raises UNKNOWN_AUTHOR for commits authored by GitHub's own bots (dependabot[bot], github-actions[bot]).
- Scorer no longer reads the path `.claude/settings.json` as a stale branch reference in CLAUDE.md.
- Sentinel runs on every push to `main` and every 6 hours instead of an hourly cron that GitHub throttled to roughly three runs a day.
- Repo report runs after every merge to `main` and weekly on Monday instead of daily.
- Daily report no longer flags a missing build command when CLAUDE.md lists one, and no longer warns about the non-provider secret-pattern toggle.

### Added
- Claude Code permissions allow/deny list, a PostToolUse hook that syntax-checks edited files, and `/preflight` and `/report` commands.
- Dependabot updates for GitHub Actions, weekly.
- This changelog.
- CLAUDE.md Communication rule: every reply ends with a one-line token meter.

## [0.1.0] - 2026-12-03

First tagged state of the repository.

### Added
- `stillwater.jsx`: single-file React prototype of a mindful notification app (2026-03-11).
- `CLAUDE.md`: architecture map and working rules for Claude Code sessions (2026-03-26).
- Zero-cost repository tooling in GitHub Actions: CI guardrails on every push (gitleaks secret scan, JSX parse check, script syntax), critical-only sentinel, daily executive report with a seven-dimension Git and Claude Code practice rubric and a 20-lesson curriculum.
- MIT license.

### Security
- Ruleset on `main`: pull request required, force-push and deletion blocked, three required status checks.
- Squash-only merges, automatic head-branch deletion.
- Secret scanning with push protection; Dependabot alerts and security updates.

[Unreleased]: https://github.com/Skeyenet/Claude-Projexts/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/Skeyenet/Claude-Projexts/releases/tag/v0.1.0
