# Changelog

All notable changes to **Uirasu** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

> **Project history note:** An initial collector/forwarder prototype was built
> in a separate private repository on 2026-12-07 and 2026-12-08. This public
> engine repository started on 2026-12-09 and is being constructed
> incrementally issue by issue toward `v0.1.0`.

## [Unreleased]

### Added

- **Repository governance & transparency:**
  - `LICENSE` establishing **All Rights Reserved (source-available)** terms
    ([ADR 0002](docs/adr/0002-all-rights-reserved-source-available-license.md)).
  - `SECURITY.md` defining private vulnerability reporting and security scope.
  - `AI-USAGE.md` documenting AI-assisted drafting and owner-led architecture
    and PR review.
  - `CHANGELOG.md` adopting Keep a Changelog and Semantic Versioning.
  - `README.md` with project overview, architecture summary, release roadmap,
    and truthful status badges.
- **Domain vocabulary:**
  - `GLOSSARY.md` defining the English Ubiquitous Language for ingestion,
    classification, pricing, links, compliance, routing, publication, and
    purchasing ([ADR 0009](docs/adr/0009-english-ubiquitous-language-and-uirasu-brand.md)).
- **Mutation testing:** weekly and on-demand `mutmut` workflow
  (`.github/workflows/mutation.yml`) with floors of 70% on `src/uirasu/domain`
  and 50% elsewhere (`scripts/mutation_gate.py`); every undetected mutant is
  listed with its diff in the job summary and a 90-day report artifact (#13).
- **Architecture Decision Records (`docs/adr/0001` – `docs/adr/0024`):**
  - Core boundaries & domain decisions (`0001–0010`): public/private boundary
    and `entry_points`, All Rights Reserved license, permitted sources and
    egress gateway, resale-first hybrid radar, `Promotion` vs. `Possible Price
    Bug` and three-level `Seller Reliability`, `Canonical URL` and self-referral
    guard, cascading `Product Key`, configurable `Niches` and Two-Phase
    Publication, English Ubiquitous Language and Uirasu brand, and the
    `v0.1.0–v0.4.0` incremental roadmap.
  - Technical & milestone decisions (`0011–0024`): `hatchling` + `uv`
    packaging, monthly GitHub DORA metrics script, dataclass core + Pydantic at
    the edges, numbered SQLite migrations via `PRAGMA user_version`, `aiohttp` +
    `protego` egress gateway, benchmark-selected optional local embeddings,
    three-level agentic purchasing with AliExpress Dropshipping API first,
    optional `scikit-learn` + `skops` supervised ML, provider-agnostic async LLM
    enricher, pure-Python model router/cache/budget guard, official Python `mcp`
    SDK over `stdio`, OpenTelemetry `TelemetryPort` with Langfuse/Phoenix
    exporters, and Discord webhooks first with gated evolution to Discord bot
    and X API v2.
- **Specifications, plans, and vertical-slice tasks (`specs/`):**
  - `specs/001-v0-1-domain-core-and-quality-pipeline/` (`v0.1.0`)
  - `specs/002-v0-2-price-history-anomaly-egress-gateway/` (`v0.2.0`)
  - `specs/003-v0-3-official-apis-ai-ml-and-affiliates/` (`v0.3.0`)
  - `specs/004-v0-4-international-expansion-and-routing/` (`v0.4.0`)

[Unreleased]: https://github.com/p-magno/uirasu/commits/main
