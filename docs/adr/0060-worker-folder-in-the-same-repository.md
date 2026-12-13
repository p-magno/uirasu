# 0060. Worker Folder in the Same Repository and Quality Gate

- **Date:** 2026-12-13
- **Status:** Accepted
- **Decides:** part of #140

## Context

ADR 0055 writes the Storefront Worker in TypeScript and left open where its code lives and how it enters SonarQube Cloud.

## Decision

The Worker lives in a `worker/` folder of the uirasu repository, with its own CI job, and is analyzed in the same SonarQube Cloud project, so one quality gate covers the engine and the Worker.

**User rationale:** The owner chose one repository with one quality gate. A separate repository would have its own CI and SonarQube project and would double the maintenance.

## Considered Options

- **Separate repository:** clean boundary, double maintenance.
