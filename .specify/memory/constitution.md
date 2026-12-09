# Uirasu Constitution

## Core Principles

### I. Ubiquitous Language & English-Only Public Repository (ADR 0009)
All code, identifiers, specifications, plans, tasks, ADRs, issues, commits, pull requests, and documentation in this public repository MUST be written in English and strictly follow the domain vocabulary defined in `GLOSSARY.md` (`Offer`, `Source`, `Product`, `Product Key`, `Discovered Product`, `Curated Item`, `Money`, `Market`, `Promotion`, `Possible Price Bug`, `Net Margin`, `Resale Opportunity`, `Seller Reliability`, `Niche`, `Canonical URL`, `Affiliate Link`, `Affiliator`, `Destination`, `Routing Rule`, `Publisher`, `Two-Phase Publication`).

### II. Strict Public-Private Boundary & Zero Secrets (ADR 0001, ADR 0002)
The public `uirasu` repository contains ONLY the pure domain core, ports, generic example adapters (`ExampleSource`, `TerminalPublisher`), training/evaluation pipelines with synthetic sample data, tests, quality gates, and documentation.
- Secrets, API keys, tokens, sessions, local machine paths, monitored channel names/lists, real collected offer history, and personal resale watchlists MUST NEVER enter this repository; they belong exclusively in the private companion repository, integrated via standard Python `entry_points`.
- Local agent configuration files (`AGENTS.md`, `CLAUDE.md`, `.agents/`) MUST stay in `.git/info/exclude` and never be committed.
- The repository is **All Rights Reserved (source-available)** (ADR 0002); documentation and badges MUST reflect this accurately and never claim an OSI open-source license.

### III. Permitted Sources Only & Compliance by Design (ADR 0003, ADR 0006)
- Uirasu ingests offers strictly from permitted sources (official retail/affiliate APIs, official store channels, public feeds, and privately configured channels). Bypassing HTTP 403 blocks, anti-bot defenses, rate limits, or CAPTCHAs is strictly prohibited.
- Outbound HTTP calls (from `v0.2.0`) route through a dedicated Egress HTTP Gateway enforcing per-domain rate limiting, `robots.txt` (RFC 9309), `Retry-After`, `ETag` caching, and SSRF-safe redirect resolution.
- **Self-referral guard (NON-NEGOTIABLE):** Every `Destination` is classified as `personal` or `third_party`. `personal` destinations MUST always receive a clean `Canonical URL` and MUST NEVER pass through an `Affiliator`.

### IV. Deterministic Domain Core, Exact Monetary Math & Honest Uncertainty (ADR 0004, ADR 0005, ADR 0007, ADR 0008)
- `v0.1.0` core domain logic MUST be pure, deterministic, and zero-I/O, runnable out of the box with `ExampleSource`, `TerminalPublisher`, and sample TOML configs (`tomllib` from Python 3.11+ stdlib).
- Monetary math MUST use `Money(amount: Decimal, currency: str)` (ISO 4217) — never floating-point types.
- `Possible Price Bug` offers MUST be isolated from historical price baselines so outliers never corrupt medians.
- `Seller Reliability` MUST explicitly distinguish `verified`, `caution`, and `unreported` (never conflating missing metadata with failed trust checks).
- `Publisher` MUST expose Two-Phase Publication (`publish` + `edit`) so slow enrichment (e.g., async LLM copy/analysis in `v0.3.0`) never adds latency to Phase 1 delivery.

### V. Test-First Vertical Slices (NON-NEGOTIABLE)
- Every feature is delivered in small, independently testable vertical slices.
- Tests MUST be written first (Red-Green-Refactor) and verified to fail before implementation.
- The test pyramid includes unit tests (`pytest`), property-based tests on pure functions (`Hypothesis`), integration/contract tests on ports and adapters, mutation testing (`mutmut` with >=70% floor on domain modules and >=50% on the rest), and curated sabotage tests on high-stakes modules (pricing, margin, self-referral guard, bug isolation).

### VI. Owner-Led Architectural Governance
- Any architectural decision not already settled in `docs/adr/0001–0010` or the standard Python quality pipeline (e.g., choosing a new third-party library, HTTP client, ML/LLM SDK, CLI framework, database migration tool, or external service) belongs exclusively to the repository owner.
- Before implementing anything dependent on an unsettled architectural choice, a `decision:` GitHub issue MUST be opened detailing all viable alternatives (practical impact, pros, cons, reversal cost, learning value, and recommendation), and dependent issues MUST be marked as blocked by it.
- Every settled architectural decision MUST be recorded as a numbered ADR in `docs/adr/NNNN-<slug>.md`.

## Quality Pipeline & Engineering Standards

Every pull request and release MUST comply with the project quality pipeline:
1. **CI on every push and PR (GitHub Actions):** Ruff (lint + format check), `pytest`, `coverage.py` XML report, and `pip-audit` dependency audit. Red CI blocks merge.
2. **SonarQube Cloud:** Mandatory quality gate check on `main`; `sonar.sources` scoped strictly to product source code (`src/uirasu`).
3. **Advanced verification:** Weekly/manual `mutmut` workflow (70% domain / 50% rest), hand-crafted sabotage test suite on critical domain rules, and `Hypothesis` property tests on pure functions.
4. **Security & transparency:** `SECURITY.md` with private reporting channel, Dependabot enabled, `AI-USAGE.md` documenting AI assistance and human review, and truthful README badges only.
5. **Versioning & Git workflow:** SemVer (`v0.1.0`–`v0.4.0`), `CHANGELOG.md`, Conventional Commits in English, small PRs closing issues (`Closes #N`), and **squash merge** with a Conventional Commit title ending in `(#PR)` and an extended body listing `* <commit>` bullets plus footers (never GitHub's default merge commit message).
6. **Documentation & metrics:** MkDocs Material site published via GitHub Pages from the repository's Markdown docs; monthly DORA metrics tracking; `docs/DESIGN-SYSTEM.md` for visual identity when UI/branding assets are introduced.
7. **No fabricated dates:** Commits, ADRs, issues, and changelogs always use real dates.

## Standard Python Toolchain (Pre-Approved)

| Concern | Tool |
|---|---|
| Language | Python 3.11+ (`tomllib`, `decimal.Decimal`, `sqlite3`) |
| Tests | `pytest` |
| Lint & Formatting | `Ruff` |
| Coverage | `coverage.py` (XML) |
| Mutation Testing | `mutmut` |
| Property Testing | `Hypothesis` |
| Dependency Audit | `pip-audit` + Dependabot |
| Static Analysis | SonarQube Cloud |
| Documentation Site | MkDocs Material |
| Local HTTP Inspection (dev) | `mitmproxy` (ADR 0003) |

Replacing any tool above or adding an unapproved third-party library requires an architectural `decision:` issue and owner approval.

## Governance

This Constitution supersedes ad-hoc practices and applies to all contributors and coding agents. Amendments require an ADR in `docs/adr/` approved by the repository owner and a version bump below.

**Version**: 1.0.0 | **Ratified**: 2026-12-09 | **Last Amended**: 2026-12-09
