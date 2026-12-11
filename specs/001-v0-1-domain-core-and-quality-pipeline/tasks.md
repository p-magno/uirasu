---
description: "Vertical-slice TDD tasks for uirasu v0.1.0"
---

# Tasks: v0.1.0 — Quality Pipeline, Pure Domain Core, and Curated Resale Flow

**Input**: `specs/001-v0-1-domain-core-and-quality-pipeline/{spec.md,plan.md}`  
**Milestone**: `v0.1.0`

## Phase 0: Architectural Decisions (Owner Approval Required)

- [x] D001 [DECISION] Choose Python packaging build backend and dependency management workflow (`pyproject.toml` + `entry_points`) → ADR 0011
- [x] D002 [DECISION] Choose monthly DORA metrics collection and reporting approach → ADR 0012

## Phase 1: Repository Governance & Quality Pipeline (PRs 1–6)

- [x] T001 [US1] Initialize Python package skeleton (`pyproject.toml`, `src/uirasu/__init__.py`, Ruff config, pytest/coverage config) *(blocked by D001)*
- [ ] T002 [US1] Add GitHub Actions CI workflow (Ruff lint/format, `pytest`, `coverage.py` XML, `pip-audit`) and Dependabot config (`.github/dependabot.yml`) *(depends on T001)*
- [ ] T003 [US1] Configure SonarQube Cloud (`sonar-project.properties` scoped to `src/uirasu`, CI upload, mandatory quality gate documentation) *(depends on T002)*
- [ ] T004 [US1] Add repository governance & transparency files (`LICENSE` All Rights Reserved, `SECURITY.md`, `AI-USAGE.md`, `CHANGELOG.md`, `README.md` with truthful badges only)
- [ ] T005 [US1] Configure MkDocs Material documentation site (`mkdocs.yml`, `docs/index.md`, GitHub Pages deploy workflow) *(depends on T004)*
- [ ] T006 [US1] Add `mutmut` mutation testing workflow (weekly + manual, >=70% domain / >=50% rest, report artifact) *(depends on T002)*
- [ ] T007 [US1] Add monthly DORA metrics collection workflow *(blocked by D002, depends on T002)*

## Phase 2: Pure Domain Core — Vertical Slices (TDD, Test-First)

- [ ] T008 [US2] Implement `Money` (`Decimal` + ISO 4217), `Market`, and locale-aware price parsing (`src/uirasu/domain/money.py`) with unit and `Hypothesis` property tests *(depends on T001)*
- [ ] T009 [US2] Implement `CanonicalUrl` value object (strip shortener/tracking/affiliate params, extract native store IDs) (`src/uirasu/domain/url.py`) with unit and `Hypothesis` tests *(depends on T001)*
- [ ] T010 [US2] Implement cascading `ProductKey` (native store ID -> normalized title signature preserving model/capacity tokens) (`src/uirasu/domain/product_key.py`) with unit and `Hypothesis` tests *(depends on T009)*
- [ ] T011 [US2] Implement `Offer`, `OfferNormalizer`, and time-window `Deduplicator` (`src/uirasu/domain/offer.py`) with unit tests *(depends on T008, T010)*
- [ ] T012 [US3] Implement TOML configuration loader and schema validation via `tomllib` (`src/uirasu/config/loader.py`) plus sample configs in `config/examples/` *(depends on T008)*
- [ ] T013 [US3] Implement `NicheClassifier` port and deterministic TOML rule adapter (`src/uirasu/ports/classifier.py`, `src/uirasu/domain/niche.py`) with unit tests *(depends on T012)*
- [ ] T014 [US3] Implement three-level `SellerReliability` (`verified`, `caution`, `unreported`) evaluator (`src/uirasu/domain/seller.py`) with unit tests *(depends on T012)*
- [ ] T015 [US3] Implement `Promotion` vs. `PossiblePriceBug` classifier with historical-baseline exclusion flag and physical-receipt warning (`src/uirasu/domain/classification.py`) with unit tests *(depends on T008, T011, T012)*
- [ ] T016 [US4] Implement curated `NetMargin` resale radar (`CuratedItem`, `ResaleOpportunity`, `caution` suppression) (`src/uirasu/domain/resale.py`) with unit and `Hypothesis` tests *(depends on T008, T010, T014, T015)*
- [ ] T017 [US4] Implement `Destination`, `RoutingRule` (`(Market, Niche, Kind)`), per-source republication policy, and domain-enforced self-referral guard (`src/uirasu/domain/routing.py`) with unit tests *(depends on T012, T013, T016)*

## Phase 3: Ports, Formatting, Plugins & Out-of-the-Box Demo

- [ ] T018 [US5] Define core ports (`Source`, `Publisher` with `publish` + `edit`, `OfferRepository`, `Affiliator`) and contract tests (`src/uirasu/ports/`, `tests/contract/`) *(depends on T011, T017)*
- [ ] T019 [US5] Implement decoupled `Formatter` for Phase 1 immediate alerts and Phase 2 updates (`src/uirasu/formatting/formatter.py`) with unit tests *(depends on T015, T016, T017)*
- [ ] T020 [US5] Implement `ExampleSource`, `TerminalPublisher`, in-memory `OfferRepository`, `entry_points` plugin loader, and offline demo runner (`src/uirasu/adapters/`, `src/uirasu/plugins.py`, `src/uirasu/demo.py`) with end-to-end integration tests *(depends on T018, T019)*

## Phase 4: Verification & Release Gate

- [ ] T021 [US1] Implement curated sabotage test suite (`tests/sabotage/`) covering `NetMargin` math, currency mismatch, self-referral guard, `PossiblePriceBug` isolation, and `caution` suppression *(depends on T016, T017)*
- [ ] T022 [US1] Manual owner gate: Review repository contents (zero secrets, All Rights Reserved notice, truthful badges) and make `p-magno/uirasu` public *(depends on T004)*
