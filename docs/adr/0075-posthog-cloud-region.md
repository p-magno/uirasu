# 0075. PostHog Cloud region for feature flags

- **Date:** 2026-12-17
- **Status:** Accepted
- **Relates to:** ADR 0074

## Context

The feature flag adapter needs a project in a specific PostHog Cloud region.
The adapter defaults to the US endpoint.

## Decision

The operator selected the United States (option A) for the feature flag project.
The recommendation considered proximity to the runner. The alternative was
the European Union (option B) for EU data residency.

## Consequences

Use the US project with the adapter's default host. Keep credentials in the
private deployment configuration. Switching regions would require provisioning
the flags in the target project and updating the runner configuration.
