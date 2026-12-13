# 0055. Storefront Worker in TypeScript

- **Date:** 2026-12-12
- **Status:** Accepted
- **Decides:** #130

## Context

ADR 0045 puts the Storefront, the link-in-bio page and the Tracked Links on a Cloudflare Worker with D1. The engine is Python; the Worker is small (record a click, redirect, build the page) and must answer fast.

## Decision

The Worker is written in TypeScript. The quality pipeline adds the default JavaScript/TypeScript tools of the owner's quality standard: ESLint and Prettier, Vitest with coverage, StrykerJS (mutation floors 70/50) and `npm audit` with Dependabot.

**User rationale:** The owner chose TypeScript because the Storefront is a web page, redirects must be fast, and Cloudflare's official documentation and test tooling are TypeScript-first. JavaScript would drop the types, and Python Workers, while keeping one language, have a newer runtime with less mature testing in Cloudflare's environment and possibly slower cold starts on a redirect.

## Considered Options

- **JavaScript:** a little less setup, no types.
- **Python Workers (Pyodide):** one language in the whole project and the current Python pipeline, but a newer runtime and less mature Worker testing.

## Consequences

- A second toolchain (Node and its lockfile) with its own CI job; where the Worker code lives in the repository and how it enters the SonarQube scope are settled in #140.
