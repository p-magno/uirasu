# 0073. SonarQube Cloud Check Fails When SONAR_TOKEN Is Missing

- **Date:** 2026-12-15
- **Status:** Accepted
- **Relates to:** `.github/workflows/ci.yml`

## Context

In `.github/workflows/ci.yml`, the `SonarQube Cloud` job previously skipped the scan with a green
status whenever `SONAR_TOKEN` was empty. That meant:

1. Dependabot pull requests passed the Sonar check without running any analysis (because GitHub
   Actions only injects Dependabot secrets, not repository Actions secrets, into Dependabot runs);
2. Any accidental deletion or misconfiguration of `SONAR_TOKEN` would silently turn a required
   quality gate into a false green check.

## Decision

1. **Fail closed when `SONAR_TOKEN` is missing:** replace the silent skip step in
   `.github/workflows/ci.yml` with an explicit failure (`exit 1`) whenever `SONAR_TOKEN` is empty,
   and run `sonarqube-scan-action` unconditionally after that guard.
2. **Register `SONAR_TOKEN` in Dependabot secrets:** the repository owner registers `SONAR_TOKEN`
   in GitHub's *Settings → Secrets and variables → Dependabot* so Dependabot pull requests are
   also analyzed by SonarQube Cloud, matching the same rule adopted in `gradear` (ADR 0023).

**User rationale:** a security and quality gate must never report green when no analysis ran;
failing closed catches missing secrets immediately and keeps the CI standard consistent across
repositories.

## Considered Options

- **Fail closed and register `SONAR_TOKEN` for Dependabot (1A, chosen):** eliminates silent false
  greens and aligns `uirasu` with `gradear`.
- **Keep skipping silently when `SONAR_TOKEN` is empty (1B):** avoids registering one secret, but
  hides broken or missing tokens behind a green check (rejected).
- **Skip the Sonar job explicitly for `dependabot[bot]` PRs (1C):** catches missing tokens on human
  PRs, but leaves Dependabot PRs unanalyzed (rejected).

## Consequences

- Until `SONAR_TOKEN` is registered in `uirasu`'s Dependabot secrets, Dependabot PRs will fail on
  the `SonarQube Cloud` job rather than passing without an analysis.
- Human PRs and pushes to `main` continue running SonarQube Cloud as before, now guaranteed not to
  skip silently.
