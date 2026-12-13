# 0055. Storefront Worker in TypeScript

- **Date:** 2026-12-12
- **Status:** Accepted
- **Decides:** #130

## Context

ADR 0045 puts the Storefront, the link-in-bio page and the Tracked Links on a Cloudflare Worker with D1. The engine is Python; the Worker is small (record a click, redirect, build the page) and must answer fast.

## Decision

The Worker lives in `worker/` and is written in TypeScript, tested with Vitest on Cloudflare's Workers test pool with a local D1. The quality pipeline adds the default JavaScript/TypeScript tools: ESLint and Prettier, Vitest coverage sent to SonarQube Cloud, StrykerJS (mutation floors 70/50) and `npm audit` with Dependabot.

**User rationale:** The owner chose TypeScript because the Storefront is a web page, redirects must be fast, Cloudflare's official documentation and test tooling are TypeScript-first, and TypeScript was already his intended second language for the web side of the project. JavaScript would drop the types and count less on a CV, and Python Workers, although generally available since September 2026, have a newer runtime with less mature testing in Cloudflare's environment and possibly slower cold starts on a redirect.

## Considered Options

- **JavaScript:** a little less setup, no types.
- **Python Workers (Pyodide):** one language in the whole project and the current Python pipeline, but a newer runtime and less mature Worker testing.

## Consequences

- A second toolchain (Node, `package-lock.json`) with its own CI job and Dependabot ecosystem.
- `sonar.sources` grows to include `worker/src`.
