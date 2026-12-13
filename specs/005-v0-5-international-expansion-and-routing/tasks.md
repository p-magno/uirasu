---
description: "Vertical-slice TDD tasks for uirasu v0.5.0"
---

# Tasks: v0.5.0 — Multi-Region & International Expansion (PT, EU, US) and Multi-Channel Routing

**Input**: `specs/005-v0-5-international-expansion-and-routing/{spec.md,plan.md}`  
**Milestone**: `v0.5.0`

## Phase 0: Architectural Decisions (Owner Approval Required)

- [x] D007 [DECISION] Choose non-Telegram `Publisher` platforms and delivery SDKs for US/EU markets (e.g., Discord Webhooks vs. Bot, X API v2 vs. Bluesky/Mastodon) → ADR 0024

## Phase 1: Regional Markets, Canonicalizers & Permitted Public Feeds

- [ ] T040 [US1] Implement Portugal (`EUR`, `pt-PT`) and EU (`EUR`/`GBP`) retailer URL canonicalizers and locale profiles (Amazon ES/DE/FR/UK, Worten, PCDIGA, Fnac, Globaldata, Radio Popular, MediaMarkt, PcComponentes, Alternate, Currys, Argos, Zalando) (`src/uirasu/markets/pt.py`, `src/uirasu/markets/eu.py`) with unit and `Hypothesis` tests
- [ ] T041 [US1] Implement US (`USD`, `en-US`) retailer URL canonicalizers and locale profile (Amazon US, Walmart, Target, Best Buy, Newegg, B&H, Costco) (`src/uirasu/markets/us.py`) with unit and `Hypothesis` tests
- [ ] T042 [US1] Implement generic permitted public RSS/Atom feed `Source` adapter routed via `EgressHttpGateway` (`src/uirasu/sources/rss_feed.py`) with offline feed fixtures

## Phase 2: Multi-Handle Routing, Localized Templates & Non-Telegram Publishers

- [ ] T043 [US2] Add localized `Formatter` templates (`pt-BR`, `pt-PT`, `en-US`, `es-ES`, `de-DE`) and multi-handle `(Market, Niche, Kind)` TOML routing sample (`config/examples/multi_market_routing.toml`) with end-to-end multi-market routing tests *(depends on T040, T041)*
- [ ] T044 [US3] Implement non-Telegram `Publisher` adapter(s) for US/EU markets conforming to `publish` + `edit` (with graceful no-op where unsupported) (`src/uirasu/publishers/`) with contract tests *(blocked by D007)*

## Phase 3: Learned Offer Score (moved from v0.4.0 by ADR 0048)

- [ ] T062 Learned Offer Score compared with the weighted score (ADR 0048 item 3) → #150
