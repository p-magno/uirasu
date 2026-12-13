# 0012. Monthly DORA Metrics Computed from GitHub by an Owned Script

- **Date:** 2026-12-09
- **Status:** Accepted
- **Decides:** #2

## Context

The quality pipeline requires the four DORA metrics (deployment frequency, lead time for changes, change failure rate, time to restore) to be computed from GitHub once a month. `uirasu` is a library, so "deploying" means publishing a release. The open question was who computes the numbers and where they are shown.

## Decision

1. A scheduled GitHub Actions workflow runs once a month (and on manual `workflow_dispatch`).
2. It runs a small Python script owned by this repository that reads GitHub Releases, merged pull requests and fix signals (`bug`-labelled issues, `revert` commits) through the GitHub API. The workflow token gets only the permissions needed to read that data and publish the report; the publishing path (commit or build-time generation) is settled in the DORA workflow issue.
3. **A deployment is a published GitHub Release** (`v0.1.0`, `v0.2.0`, …); a change failure is a release that needed a fix or revert.
4. The script writes a Markdown report to `docs/metrics/dora.md`, published by the documentation site, and keeps a JSON snapshot as a workflow artifact.
5. The metric calculations are pure functions covered by unit tests (property tests where they help). The script is tooling, not product code, so it stays outside `sonar.sources` and the mutation targets.

**User rationale:** The owner wanted the numbers to be visible to portfolio reviewers on the public documentation site and to understand how each metric is defined, rather than trust a ready-made Marketplace action whose definitions are not his and whose code would run with the repository token, or an external SaaS that needs repository access and hides the numbers behind a login. A manual monthly table was rejected because it is easy to forget and not computed from GitHub.

## Publishing path (decided 2026-12-13, #14)

The report is **generated when the documentation site is built** (k3): the site workflow (#12) runs `scripts/dora.py` on every push to `main` and once a month, and publishes the Markdown as `docs/metrics/dora.md`; nothing is committed to the repository. Until the site exists, the monthly workflow (`.github/workflows/dora.yml`, read-only token) writes the report to the run summary and keeps the Markdown and JSON as a 90-day artifact.

**User rationale:** The owner chose to generate the report at build time (k3) so no automation ever writes to the protected `main` and no monthly pull request has to be unblocked by hand: a pull request opened by the Actions token does not trigger the required checks.

Rejected for the publishing path: **committing the report directly to `main`** (k1), which needs the automation to bypass the branch protection, and **a monthly pull request** (k2), whose required checks never run when the Actions token opens it.

## Considered Options

Options presented in the decision round of 2026-12-09 (the issue's list plus other viable options):

- **Ready-made Marketplace action:** Almost no code, but third-party code runs with the repository token, and its notion of "deployment" (often environment deployments) does not match release-based delivery.
- **External SaaS dashboard (LinearB, Swarmia, Sleuth):** Ready-made charts, but an external account with repository access, a limited free tier, and numbers hidden behind a login.
- **Manual monthly table:** No code, but easy to forget and error-prone, and not "computed from GitHub".

## Consequences

- About 100 lines of script and tests to maintain.
- The first meaningful numbers appear after the first releases (`v0.1.0` onward).
