# 0012. Monthly DORA Metrics Computed from GitHub by an Owned Script

- **Date:** 2026-12-09
- **Status:** Accepted
- **Decides:** #2

## Context

The quality pipeline requires the four DORA metrics (deployment frequency, lead time for changes, change failure rate, time to restore) to be computed from GitHub once a month. `uirasu` is a library, so "deploying" means publishing a release. The open question was who computes the numbers and where they are shown.

## Decision

1. A scheduled GitHub Actions workflow runs once a month (and on manual `workflow_dispatch`).
2. It runs a small Python script owned by this repository that reads GitHub Releases, merged pull requests and fix signals (`bug`-labelled issues, `revert` commits) through the GitHub API with a read-only token.
3. **A deployment is a published GitHub Release** (`v0.1.0`, `v0.2.0`, …); a change failure is a release that needed a fix or revert.
4. The script writes a Markdown report to `docs/metrics/dora.md`, published by the documentation site, and keeps a JSON snapshot as a workflow artifact.
5. The metric calculations are pure functions covered by unit and property tests, coverage and mutation testing like the rest of the code.

**User rationale:** The owner accepted the recommended option as presented: free, reproducible, visible on the public documentation site for portfolio reviewers, with no third-party account, and the owner learns how each metric is defined and computed.

## Considered Options

- **Ready-made Marketplace action:** Almost no code, but third-party code runs with the repository token, and its notion of "deployment" (often environment deployments) does not match release-based delivery.
- **External SaaS dashboard (LinearB, Swarmia, Sleuth):** Ready-made charts, but an external account with repository access, a limited free tier, and numbers hidden behind a login.
- **Manual monthly table:** No code, but easy to forget and error-prone, and not "computed from GitHub".

## Consequences

- About 100 lines of script and tests to maintain.
- The first meaningful numbers appear after the first releases (`v0.1.0` onward).
