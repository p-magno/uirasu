---
description: "Vertical-slice TDD tasks for uirasu v0.4.0"
---

# Tasks: v0.4.0 — Distribution in Brazil

**Input**: `specs/004-v0-4-distribution-in-brazil/{spec.md,plan.md}`  
**Milestone**: `v0.4.0`

## Phase 0: Architectural Decisions (Owner Approval Required)

- [x] D008 [DECISION] Worker language and runtime for the Storefront and Tracked Links (TypeScript, JavaScript or Python Workers) → #130 → ADR 0055 (TypeScript)
- [x] D009 [DECISION] Image library for Offer Cards → #131 → ADR 0056 (Pillow)
- [x] D010 [DECISION] Domain for the Storefront and Tracked Links (own domain or `workers.dev`) → #132 → ADR 0057 (workers.dev first)

## Phase 1: Affiliates and Attribution (US1)

- [ ] T045 [US1] AliExpress Affiliator over the official affiliate API → #133
- [ ] T046 [US1] Spike: Mercado Livre and Magalu affiliate terms and parameter-built links → #134
- [ ] T047 [US1] Mercado Livre and Magalu Affiliators in the private repository with the ADR 0043 guardrails *(depends on T046)* → #135
- [ ] T048 [US1] Attribution Tag per Destination in every Affiliator → #136

## Phase 2: Sources, Provenance and Perks (US2)

- [ ] T049 [US2] Monitored Telegram channels eligible for public republication with a facts-only guard → #137
- [ ] T050 [US2] Source Provenance report → #138
- [ ] T051 [US2] Perk kind: classifier rules, general channel and related Niche channels → #139
- [ ] T062 [US2] Telegram Source plugin feeding the collector's posts to the engine (private repository) → #166
- [ ] T063 [US2] Telegram Publisher for public channels through the Bot API (private repository) *(depends on T062)* → #167
- [ ] T064 [US2] Run the engine on the owner's PC next to the collector *(depends on T062, T063)* → #168

## Phase 3: Storefront and Tracked Links (US3)

- [ ] T052 [US3] Worker + D1: Tracked Links with click logging and HTTP 302 *(blocked by D008, D010)* → #140
- [ ] T053 [US3] Worker: Storefront and link-in-bio pages, ended Offers removed *(blocked by D008)* → #141
- [ ] T054 [US3] StorefrontPublisher pushing Offers and removals to the Worker *(depends on T052)* → #142

## Phase 4: Commission and Dashboard (US4)

- [ ] T055 [US4] Commission report importers (Shopee, Awin, AliExpress APIs; Amazon CSV) *(depends on T048)* → #143
- [ ] T056 [US4] Private FastAPI dashboard over Tailscale *(depends on T052, T055)* → #144

## Phase 5: Score and Cards (US5)

- [ ] T057 [US5] Weighted Offer Score with TOML weights and breakdown → #145
- [ ] T058 [US5] Official product images and Offer Card renderer *(blocked by D009)* → #146

## Phase 6: Buffer and Outbox (US6)

- [ ] T059 [US6] Spike: Buffer free plan with X, GraphQL post with image → #147
- [ ] T060 [US6] BufferPublisher for Threads, Pinterest and X *(depends on T057, T059)* → #148
- [ ] T061 [US6] Offer Outbox JSON Lines publisher with JSON Schema and contract tests → #149
