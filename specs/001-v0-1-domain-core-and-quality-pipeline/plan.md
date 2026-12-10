# Implementation Plan: v0.1.0 — Quality Pipeline, Pure Domain Core, and Curated Resale Flow

**Branch**: `001-v0-1-domain-core-and-quality-pipeline` | **Date**: 2026-12-09 | **Spec**: [spec.md](./spec.md)

## Summary

Establish the full engineering quality pipeline from the first pull requests and implement `uirasu`'s pure, zero-I/O Python 3.11+ domain core (`Money`, `Market`, `CanonicalUrl`, `ProductKey`, `Offer`, `NicheClassifier`, `SellerReliability`, `Promotion`/`PossiblePriceBug`, `NetMargin` resale radar, `RoutingRule` with self-referral guard, `Formatter`, ports, `entry_points` loader, and offline `ExampleSource` + `TerminalPublisher` demo).

## Technical Context

- **Language/Version**: Python 3.11+ (`tomllib`, `decimal.Decimal`, `dataclasses`, `typing.Protocol`, `importlib.metadata.entry_points`)
- **Primary Dependencies**: Zero third-party dependencies in the `v0.1.0` domain core; `pydantic` v2 only in adapters such as the TOML loader (ADR 0013); dev/quality dependencies pre-approved (`pytest`, `ruff`, `coverage`, `mutmut`, `hypothesis`, `pip-audit`, `mkdocs-material`). Build backend `hatchling` and environment manager `uv` (ADR 0011).
- **Storage**: None in `v0.1.0` (in-memory `OfferRepository` for deduplication window; SQLite arrives in `v0.2.0`).
- **Testing**: `pytest` (unit, integration, contract, sabotage), `Hypothesis` (property), `mutmut` (mutation >=70% domain / >=50% rest), `coverage.py` XML.
- **Target Platform**: Cross-platform Python package (macOS / Linux CI).
- **Project Type**: Installable Python library + minimal example CLI runner (`python -m uirasu.demo`).
- **Performance Goals**: Phase 1 deterministic evaluation + formatting in <5 ms per offer.
- **Constraints**: 100% offline deterministic core, zero secrets, English-only codebase, All Rights Reserved license.

## Constitution Check

- [x] English Ubiquitous Language aligned with `GLOSSARY.md` (Principle I)
- [x] Zero secrets / channel names / local paths; `AGENTS.md`, `CLAUDE.md`, `.agents/` excluded (Principle II)
- [x] All Rights Reserved license and truthful badges only (Principle II / ADR 0002)
- [x] Self-referral guard structurally enforced in routing layer (Principle III / ADR 0006)
- [x] `Decimal` for `Money`, three-level `SellerReliability`, `PossiblePriceBug` baseline isolation, `publish`+`edit` contract (Principle IV)
- [x] TDD vertical slices + full quality pipeline (Principle V)
- [x] Unsettled choices (build backend, DORA reporting) deferred to `decision:` issues (Principle VI)

## Project Structure

```text
src/uirasu/
├── __init__.py
├── domain/
│   ├── __init__.py
│   ├── money.py          # Money (Decimal + ISO 4217), Market, Locale price parsing
│   ├── url.py            # CanonicalUrl stripping & native store ID extraction
│   ├── product_key.py    # Cascading ProductKey (native ID -> normalized title signature)
│   ├── offer.py          # Offer, CuratedItem, OfferNormalizer, Deduplicator
│   ├── niche.py          # Niche taxonomy & TOML rule classifier
│   ├── seller.py         # SellerReliability (verified | caution | unreported)
│   ├── classification.py # Promotion vs. PossiblePriceBug
│   ├── resale.py         # NetMargin calculation & ResaleOpportunity radar
│   └── routing.py        # Destination, RoutingRule, self-referral guard
├── ports/
│   ├── __init__.py
│   ├── source.py         # Source protocol
│   ├── publisher.py      # Publisher protocol (publish + edit)
│   ├── classifier.py     # NicheClassifier protocol
│   ├── repository.py     # OfferRepository protocol
│   └── affiliator.py     # Affiliator protocol (contract only in v0.1.0)
├── config/
│   ├── __init__.py
│   └── loader.py         # TOML configuration loader (tomllib) & validation
├── formatting/
│   ├── __init__.py
│   └── formatter.py      # Decoupled message formatter (Phase 1 & Phase 2 updates)
├── adapters/
│   ├── __init__.py
│   ├── example_source.py     # ExampleSource (synthetic offers)
│   ├── terminal_publisher.py # TerminalPublisher (publish + in-place edit log)
│   └── memory_repository.py  # In-memory OfferRepository for deduplication
├── plugins.py            # importlib.metadata entry_points discovery
└── demo.py               # Zero-credential end-to-end demo runner

config/examples/          # Sample TOML files (niches, sellers, curated, routing)
tests/
├── unit/
├── property/             # Hypothesis tests
├── integration/
├── contract/             # Port contract tests
└── sabotage/             # Hand-crafted domain defect tests
docs/
├── adr/                  # ADRs 0001-0010+
└── index.md              # MkDocs Material docs
```

## Complexity Tracking

No constitution violations. Every module maps directly to a bounded concept in `GLOSSARY.md` and ADRs 0001–0010.
