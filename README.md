# Uirasu

English | [Português (Brasil)](README.pt-BR.md)

[![CI](https://github.com/p-magno/uirasu/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/p-magno/uirasu/actions/workflows/ci.yml)
[![Quality Gate](https://sonarcloud.io/api/project_badges/measure?project=p-magno_uirasu&metric=alert_status)](https://sonarcloud.io/summary/new_code?id=p-magno_uirasu)
[![Coverage](https://sonarcloud.io/api/project_badges/measure?project=p-magno_uirasu&metric=coverage)](https://sonarcloud.io/component_measures?id=p-magno_uirasu&metric=coverage)
[![Mutation](https://github.com/p-magno/uirasu/actions/workflows/mutation.yml/badge.svg?branch=main)](https://github.com/p-magno/uirasu/actions/workflows/mutation.yml)
[![DORA metrics](https://github.com/p-magno/uirasu/actions/workflows/dora.yml/badge.svg)](https://p-magno.github.io/uirasu/metrics/dora/)
[![License: All Rights Reserved](https://img.shields.io/badge/License-All%20Rights%20Reserved-374151)](./LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB)](./docs/adr/0011-packaging-hatchling-and-uv.md)
[![Release](https://img.shields.io/github/v/release/p-magno/uirasu)](https://github.com/p-magno/uirasu/releases/latest)
[![Docs](https://github.com/p-magno/uirasu/actions/workflows/docs.yml/badge.svg?branch=main)](https://p-magno.github.io/uirasu/)

**Uirasu** (*Uiraçu*, the Tupi-Guarani name of the Brazilian Harpy Eagle, *Harpia harpyja*) is a multi-market deal intelligence, resale radar, and publication engine designed in Python 3.11+.

It ingests **Offers** from permitted **Sources**, normalizes multi-currency pricing and **Canonical URLs**, evaluates **Seller Reliability**, separates **Promotions** from **Possible Price Bugs**, calculates exact **Net Margin** for curated resale tracking, and routes alerts to personal or public **Destinations** with compliance enforced by design.

> **Current status & origin:** An initial collector/forwarder prototype was built in a separate private repository on **2026-12-07 – 2026-12-08**. This public engine repository started on **2026-12-09** and is being built cleanly, **issue by issue**, from its domain glossary, Architecture Decision Records, and milestone specifications.
>
> Today, `main` contains the domain glossary, the Architecture Decision Records in [`docs/adr/`](./docs/adr/), specifications/plans/tasks for every milestone, repository governance, CI quality gates (Ruff, `pytest` with 100% line and branch coverage, `pip-audit`, SonarQube Cloud, weekly mutation testing, a sabotage suite), the whole pure domain core, the ports with their contract tests, the offline adapters and demo, the resilient runner with Docker, the Egress HTTP Gateway, the SQLite price history with the hybrid resale radar, and the first real Source (RSS/Atom feeds). `v0.1.0`, released on 2026-12-12, is the first release.

---

## Subscriber watch suggestions

The application API in `uirasu.app.watch_suggestions` compares curated color variants
over 45 days. It requires 14 common covered days and at least three verified promotion
days, with more than the original on those days. Up to three alternatives can be
explicitly selected for one watch. The command client supplies the alias catalog and
fresh evidence. Manual setup remains available without either input.

Run `uv run pytest -k "watch_suggestions or subscriber_watch"` with the #211 evidence module.

## Shopper action: open the store, never order

Every alert carries a **shopper action** (`AlertMessage.action`, [ADR 0088](./docs/adr/0088-shopper-action-on-alerts.md), #212): the URL the button opens, its kind (`product` or `cart`) and why. `link` always equals `action.url`, so a Publisher that does not know the field keeps working; one that knows it labels the button "Abrir na loja" or "Abrir carrinho". Uirasu only builds a URL: the shopper reviews, checks out and pays in the store. It never places an order, submits credentials or marks a purchase.

- **Cart links only with an official source.** A retailer enters `CART_BUILDERS` (`domain/shopper_action.py`) only with a current official document linked here and a test. Its builder must keep the attribution of the publishable link.
- **Stale offers.** An offer seen more than 6 hours before the alert is built opens the product page and warns "O preço pode ter mudado; confira na loja."

Research of 2026-12-17 over the 28 recognized retailers found **no usable official cart link**, so every action opens the product page:

| Retailer(s) | Finding |
|---|---|
| Amazon | The PA-API 5 "Add to Cart form" page ([link](https://webservices.amazon.com/paapi5/documentation/add-to-cart-form.html)) now redirects to the PA-API 5 deprecation notice, which does not mention the form; Brazil coverage cannot be confirmed, and Amazon carries no tag ([ADR 0064](./docs/adr/0064-amazon-offers-untagged-until-the-product-api.md)). |
| VTEX stores (Copag, Época, Amobeleza, Pague Menos, Telhanorte) | VTEX documents `/checkout/cart/add?sku=&qty=&seller=&sc=` at platform level ([link](https://newhelp.vtex.com/docs/tutorials/how-to-assemble-the-cart-url)); it needs the SKU id and each store's sales channel, which a product page does not give us. Cart URLs that already arrive this way are labelled as a cart; past 6 hours they keep the cart with the warning, since no product page exists. |
| Mercado Livre, Shopee, Magalu, AliExpress | Official developer documentation covers orders and sales only, with no cart link. |
| Kabum, Terabyte, Pichau, Nike, Adidas, Netshoes, Centauro, Dafiti, Zattini, Drogasil, Droga Raia, Casas Bahia, Ponto, Extra, Vivo, Asus, Loja do Mecânico, Nuuvem | No public cart documentation found. |

The private Telegram Publisher should read `message.action` to label its button; until then it keeps showing "Ver oferta" with the same URL.

## Offer Outbox for the video project

The `offer_outbox` Publisher ([ADR 0054](./docs/adr/0054-offer-outbox-for-the-sister-video-project.md), [ADR 0091](./docs/adr/0091-offer-outbox-line-contract.md), #149) appends every alert routed to its Destination as one line of a JSON Lines file, the Offer Outbox, which the owner's video project only reads. The Destination's `target` is the file path. Each line follows [`schemas/offer-outbox/v1.schema.json`](./schemas/offer-outbox/v1.schema.json) (also shipped in the package as `uirasu/schemas`) and carries `schema_version`, the alert's text parts and its facts (store, price in minor units, reference price, recent median); an amount below one minor unit (an Offer at R$ 0,005) or a store id over 1000 characters is left out of the facts, and the alert still reaches every Destination with its price text. A Phase 2 edit appends a new line with the same `publication_id` and the next `revision`; readers keep the highest revision and ignore fields they do not know. A write that fails half-way leaves a cut last line; the Publisher then refuses every later write (`OfferOutboxDamagedError`) and never rewrites the file, until the incomplete line is removed by hand. The publication id the engine stores is `<target>#outbox-<32 hex>` and must fit 200 characters, so a `target` longer than 160 characters is refused before anything is written. It is off in the sample configuration (`config/examples/routing.toml` shows how to add it). Run `uv run pytest tests/integration/test_offer_outbox.py` to validate written lines against the schema.

## Shopee affiliate links

Off by default. Set `SHOPEE_AFFILIATE_ID` (digits), give every third-party destination in
`routing.toml` its own `attribution_tag` (lowercase letters and digits), and run with
`--affiliator shopee`. Product links of `shopee.com.br` then go out through Shopee's documented
redirect, with the tag as `sub_id`; personal destinations and other stores are unchanged
([ADR 0095](./docs/adr/0095-shopee-links-built-from-the-affiliate-id.md)). The link is only text:
do not open it to test, since that counts as a click.

## Core Design Principles

Every concept below maps directly to [`GLOSSARY.md`](./GLOSSARY.md) and an accepted ADR in [`docs/adr/`](./docs/adr/):

- [Offline Stage 2 classifiers](./docs/ml-classifier.md) train and evaluate Niches and comment signals with `uirasu[ml]`.
- [Rules vs. trained ML vs. LLM](./docs/ml-benchmark.md): a reproducible benchmark on the same synthetic titles, with F1, confusion matrices, latency and cost.
- **Exact multi-currency domain model:** Prices and **Net Margins** use `Money(amount: Decimal, currency: str)` (ISO 4217) and `Market` / `Locale` parsing — never floating-point math ([ADR 0004](./docs/adr/0004-resale-before-affiliates-and-hybrid-radar.md), [ADR 0010](./docs/adr/0010-incremental-release-cuts-and-international-expansion.md)).
- **Clean identity & deduplication:** **Canonical URL** strips tracking and third-party affiliate parameters; cascading **Product Key** resolves native retailer IDs first and falls back to normalized title signatures, with EAN/GTIN planned for `v0.3.0` ([ADR 0006](./docs/adr/0006-canonical-url-and-affiliator-self-referral-guard.md), [ADR 0007](./docs/adr/0007-cascading-product-key-and-ean-evolution.md)).
- **Honest uncertainty:** **Seller Reliability** explicitly distinguishes `verified`, `caution`, and `unreported` instead of conflating missing metadata with failed trust checks. **Possible Price Bugs** are flagged with cancellation/receipt warnings and excluded from historical baselines ([ADR 0005](./docs/adr/0005-promotion-vs-price-bug-and-seller-reliability.md)).
- **Compliance by design:** Permitted sources only — zero HTTP 403, anti-bot, or CAPTCHA circumvention ([ADR 0003](./docs/adr/0003-permitted-sources-and-legitimate-egress-gateway.md)). A structural self-referral guard ensures `personal` **Destinations** always receive clean **Canonical URLs** and never pass through an **Affiliator** ([ADR 0006](./docs/adr/0006-canonical-url-and-affiliator-self-referral-guard.md)).
- **Low-latency Two-Phase Publication:** Phase 1 publishes deterministic essentials immediately (`Publisher.publish`); Phase 2 updates the message in place (`Publisher.edit`) once slower enrichment completes ([ADR 0008](./docs/adr/0008-niches-two-phase-publication-and-ai-training-track.md)).
- **Strict public/private separation:** All private channel lists, credentials, sessions, real offer history, and personal resale watchlists live exclusively in a separate private sources repository that integrates with `uirasu` through standard Python `entry_points` ([ADR 0001](./docs/adr/0001-public-private-boundary-and-entry-points.md)).

---

## Architecture Overview

Uirasu uses a hexagonal (ports-and-adapters) architecture with a pure, zero-I/O standard-library dataclass core (`src/uirasu/domain/`) and validated adapters at the edges ([ADR 0013](./docs/adr/0013-dataclass-core-and-pydantic-at-the-edges.md)):

```text
Permitted Sources (official APIs, RSS/Atom feeds, ExampleSource, or private entry_points plugins)
        │
        ▼
┌──────────────────────────────────────────────────────────────────────┐
│                      Pure Domain Core (v0.1.0)                       │
│                                                                      │
│  OfferNormalizer ──► CanonicalUrl + ProductKey ──► Deduplicator      │
│         │                                                            │
│         ├──► NicheClassifier (TOML rules; ML in v0.3.0)              │
│         ├──► SellerReliability (verified | caution | unreported)     │
│         ├──► Promotion vs. PossiblePriceBug                          │
│         └──► NetMargin Resale Radar (CuratedItem -> ResaleOpportunity)│
└──────────────────────────────────────────────────────────────────────┘
        │
        ▼
  Routing Rules (Market, Niche, Kind) + Self-Referral Guard (ADR 0006)
        │
        ├──► personal Destination    ──► CanonicalUrl ONLY ──► Publisher (publish / edit)
        └──► third_party Destination ──► Optional Affiliator ─► Publisher (publish / edit)
```

External domain rules (niches, seller thresholds, sample curated items, routing) are loaded from commented TOML files using Python 3.11+'s built-in `tomllib` ([ADR 0001](./docs/adr/0001-public-private-boundary-and-entry-points.md)).

---

### Optional delivery queues

Inject one `DeliveryQueues` per bot into `Engine.delivery` with explicit bot and target
intervals in seconds. Ready editorial and personal sends alternate. Publishers can
raise `RetryAfterError(seconds, bot_wide=...)` to defer one target or the entire bot.
The default Engine keeps direct delivery.

For owner alerts, inject `SubscriberDelivery` into `Engine.subscribers` with a
`SubscriberWatchMatcher` and a trusted mapping from authenticated owner IDs to
personal destinations. Each destination ID must equal its owner ID and its target
must be private and unique. The caller verifies transport ownership. The Engine
checks the watch again before each attempt. Await `subscribers.drain()` before
closing the event loop, stores or publishers. Pending tasks live in memory.
Saved receipts suppress replay, but a lost acknowledgement can still cause a
duplicate. Operator edits skip subscriber receipts.

Run `uv run pytest tests/integration/test_delivery.py` for the offline burst simulation.

### Watch chat on Telegram (pilot)

`uirasu.app.watch_chat_intake.attach_watch_chat(engine, token=..., invite_code=...,
watch_database=..., state_dir=..., flags=...)` connects the watch chat to the bot's single
long-poll reader and gives the Engine owner-only delivery from the `subscribers` table of the
watch store (ADR 0086 and
[ADR 0087](./docs/adr/0087-pilot-intake-wiring-blocks-and-subscriber-ids.md)). The core reads no
secret: the private motor passes the token, the invite code and the flags, then runs
`intake.run()` next to the Sources. People join with `/start <code>` in a private chat, stop with
`/parar` (watches stay) and come back with `/start`. The intake reads updates only while the
`enable_watch_chat` flag is on; it is off by default and while PostHog fails. A Publisher raises
`RecipientBlockedError` when a person blocked the bot, and `my_chat_member` updates record blocks
and unblocks. Passing `aliases=` and `evidence=` (criteria -> fresh #208 snapshot) makes the
summaries of new and edited watches offer evidence-backed variants (`EvidenceWatchChat`).

When a post lists several products and its Source could not tell which one the price belongs to, the
Source sets `price_item_unknown` and the personal alert asks the reader to check the price. Nothing
public changes
([ADR 0120](./docs/adr/0120-the-personal-alert-says-when-the-price-may-be-of-another-item.md)).

A Source that may not open a store link can still send the post as an `UncheckedPost`. It reaches
only these personal alerts, never a channel, the storefront, the price history or a model; the
message has the address of the post and says that nobody checked the product. The
`enable_unchecked_alerts` flag turns it on; it is off by default and while PostHog fails
([ADR 0116](./docs/adr/0116-a-personal-alert-may-go-out-without-a-checked-store-link.md)).

Run `uv run pytest tests/integration/test_watch_chat_intake.py tests/integration/test_telegram_watch_chat.py`
for the offline end-to-end flow with synthetic Telegram traffic.

### Offer Score

For outlets that take only a few Offers a day, `score_offer` gives each Offer a total from
0 to 100 and explains it criterion by criterion: the sub-score, its weight and its points
(ADR 0048). Each criterion has a fixed scale from `scoring.toml` (ADR 0059), and a criterion
without data is left out with the other weights renormalized, so little data is never a
penalty. The general channel still uses Great Deal.

```python
from decimal import Decimal
from uirasu.config.scoring import load_score_rules
from uirasu.domain.offer_score import Criterion, ScoreInputs, score_offer
from uirasu.domain.seller import ReliabilityLevel

rules = load_score_rules("config/examples")
inputs = ScoreInputs(
    discount_percent=Decimal(25),  # below the Product's usual price
    seller_reliability=ReliabilityLevel.VERIFIED,
    commission_percent=Decimal(5),
    purchase_comments=1,
    store="amazon",
)
score = score_offer(inputs, rules)
assert score.total == Decimal("64.75")
assert score.of(Criterion.DISCOUNT).points == 20
```

Run `uv run pytest tests/unit/test_offer_score.py` to check the scales and the properties.

## Release Roadmap

Uirasu is organized into five incremental milestones ([ADR 0010](./docs/adr/0010-incremental-release-cuts-and-international-expansion.md)):

| Milestone | Focus | Status | Specification |
| --- | --- | --- | --- |
| **`v0.1.0`** | Quality pipeline, pure domain core (`Money`, `Market`, `CanonicalUrl`, `ProductKey`, `Niche`, `SellerReliability`, `NetMargin` radar, self-referral guard), ports, `entry_points`, and zero-credential offline demo | Released as `v0.1.0` | [001 spec](./specs/001-v0-1-domain-core-and-quality-pipeline/spec.md) |
| **`v0.2.0`** | SQLite price history (`PRAGMA user_version` migrations), continuous `Discovered Product` tracking, historical anomaly detection, and legitimate Egress HTTP Gateway (`aiohttp` + `protego`) | Core done (in `v0.1.0`); embeddings pending; gateway documented in [`docs/egress-gateway.md`](./docs/egress-gateway.md) | [002 spec](./specs/002-v0-2-price-history-anomaly-egress-gateway/spec.md) |
| **`v0.3.0`** | Official retail/affiliate APIs, EAN/GTIN identity, optional local embeddings, supervised ML (`scikit-learn` + `skops`), async LLM enrichment + model router/budget guard, read-only MCP assistant, OpenTelemetry telemetry, and gated `Affiliator` | In progress (EAN/GTIN identity done) | [003 spec](./specs/003-v0-3-official-apis-ai-ml-and-affiliates/spec.md) |
| **`v0.4.0`** | Distribution in Brazil: more affiliate programs, Telegram sources with provenance, Perks, Storefront and Tracked Links, per-channel commission, private dashboard, Offer Score, Offer Cards, Buffer | Specified & planned | [004 spec](./specs/004-v0-4-distribution-in-brazil/spec.md) |
| **`v0.5.0`** | International expansion (`PT`, `EU`, `US`), non-Telegram publishers (Discord webhooks first, gated X API v2), and multi-handle `(Market, Niche)` routing | In progress (RSS/Atom feed Source done) | [005 spec](./specs/005-v0-5-international-expansion-and-routing/spec.md) |

---

## Documentation

| Resource | Purpose |
| --- | --- |
| [`enrichment.md`](./docs/enrichment.md) | Optional Phase 2 routing, response cache and daily USD budget |
| [`telemetry.md`](./docs/telemetry.md) | Optional OpenTelemetry traces for Offer latency, token usage and estimated cost |
| [`GLOSSARY.md`](./GLOSSARY.md) | Canonical Ubiquitous Language shared across docs, specs, and code |
| [`docs/mcp-server.md`](./docs/mcp-server.md) | Read-only price history, resale queries and the local assistant with `uirasu[mcp]` |
| [`docs/agent-plugin.md`](./docs/agent-plugin.md) | Installable read-only plugin: the MCP server and the `uirasu-deals` skill for Claude Code, Antigravity and Orca |
| [`docs/adr/`](./docs/adr/) | Accepted Architecture Decision Records with options and owner rationale ([index](./docs/adr/index.md)) |
| [`specs/`](./specs/) | Feature specifications, implementation plans, and vertical-slice TDD tasks for `v0.1.0–v0.5.0` |
| [`SECURITY.md`](./SECURITY.md) | Private vulnerability reporting policy and security boundaries |
| [`AI-USAGE.md`](./AI-USAGE.md) | Transparent record of AI-assisted work and owner review |
| [`CHANGELOG.md`](./CHANGELOG.md) | Release and unreleased history (Keep a Changelog + SemVer) |
| [`LICENSE`](./LICENSE) | All Rights Reserved (source-available) notice |

### Selected Architecture Decisions

- **Boundaries & governance:** [ADR 0001 (Public/Private Boundary)](./docs/adr/0001-public-private-boundary-and-entry-points.md) · [ADR 0002 (All Rights Reserved)](./docs/adr/0002-all-rights-reserved-source-available-license.md) · [ADR 0009 (English & Uirasu Brand)](./docs/adr/0009-english-ubiquitous-language-and-uirasu-brand.md)
- **Domain & compliance:** [ADR 0003 (Permitted Sources & Egress Gateway)](./docs/adr/0003-permitted-sources-and-legitimate-egress-gateway.md) · [ADR 0004 (Resale Radar)](./docs/adr/0004-resale-before-affiliates-and-hybrid-radar.md) · [ADR 0005 (Bug vs. Promotion & Seller Trust)](./docs/adr/0005-promotion-vs-price-bug-and-seller-reliability.md) · [ADR 0006 (Self-Referral Guard)](./docs/adr/0006-canonical-url-and-affiliator-self-referral-guard.md) · [ADR 0007 (Product Key)](./docs/adr/0007-cascading-product-key-and-ean-evolution.md) · [ADR 0008 (Niches & Two-Phase Publication)](./docs/adr/0008-niches-two-phase-publication-and-ai-training-track.md)
- **Engineering toolchain:** [ADR 0011 (`hatchling` + `uv`)](./docs/adr/0011-packaging-hatchling-and-uv.md) · [ADR 0012 (Monthly DORA Metrics)](./docs/adr/0012-monthly-dora-metrics-from-github.md) · [ADR 0013 (Dataclasses Core + Pydantic Edges)](./docs/adr/0013-dataclass-core-and-pydantic-at-the-edges.md)

---

## Quality Pipeline (Rolling Out in `v0.1.0`)

Uirasu enforces an engineering quality pipeline from the first code pull requests (see [`specs/001-v0-1-domain-core-and-quality-pipeline/plan.md`](./specs/001-v0-1-domain-core-and-quality-pipeline/plan.md)):

- **Packaging & tooling:** Python 3.11+, `hatchling`, and `uv` ([ADR 0011](./docs/adr/0011-packaging-hatchling-and-uv.md)).
- **Automated CI checks:** `Ruff` (lint + format), `pytest`, `coverage.py` XML reports, `pip-audit`, and Dependabot.
- **Static analysis & advanced verification:** SonarQube Cloud quality gate (scoped to `src/uirasu`), `Hypothesis` property tests, `mutmut` mutation testing (>=70% domain / >=50% non-domain), and curated sabotage tests on high-stakes invariants.
- **Documentation & delivery metrics:** the [documentation site](https://p-magno.github.io/uirasu/) (MkDocs Material) and monthly GitHub DORA metrics on its [DORA Metrics page](https://p-magno.github.io/uirasu/metrics/dora/) ([ADR 0012](./docs/adr/0012-monthly-dora-metrics-from-github.md)).

> **Truthful badges policy:** a badge is added only when what it shows is real and publicly verifiable: CI, the SonarQube Cloud quality gate and coverage, mutation testing, the documentation build, DORA metrics, and the latest release.

---

## Try the Offline Demo

The demo runs the sample configuration (`config/examples/`) through the whole pipeline with the `example` Source and the `terminal` Publisher, both loaded as `entry_points` plugins, with no credentials and no network:

```bash
git clone https://github.com/p-magno/uirasu.git
cd uirasu
uv sync
uv run python -m uirasu.demo
```

The same sample runs in the hardened container (multi-stage, non-root, no network):

```bash
docker compose up --build
```

It prints a curated Resale Opportunity sent to the personal radar with the clean link, a Possible Price Bug, a Resale Opportunity suppressed for a `caution` seller, the reminder for an `unreported` seller, a Great Deal confirmed by purchase comments and one at its target price reaching the general channel, and a Phase 2 edit. Start with [`GLOSSARY.md`](./GLOSSARY.md) and the decisions in [`docs/adr/`](./docs/adr/).

### Perks

The optional `[perks]` table in [classification.toml](config/examples/classification.toml) matches whole phrases in the extracted title, ignoring case and accents. The first matching kind wins. A matching post needs a link and can leave the raw price empty. The engine skips expired benefits and any Perk whose canonical link it already published within the deduplication window of this run, and routes the rest through the `perk` rules in [routing.toml](config/examples/routing.toml). Use a wildcard for the general channel and a named Niche for each related channel. Source republication permissions still apply.

Run `uv run pytest tests/unit/test_perk_routing.py` for offline examples.

---

## Compare primary-product rules offline

After installing the project, run `python scripts/evaluate_primary.py` to compare
the current classifier and an experimental scorer on synthetic Portuguese titles.
The JSON report includes explanations, ambiguous IDs, precision, recall, changes
to example routes and latency. See [ADR 0089](docs/adr/0089-offline-primary-product-scoring.md)
for limitations. The experiment never publishes alerts.

## License

Copyright (c) 2026 Pedro Magno. **All Rights Reserved** (source-available).

This repository is publicly viewable for reading, study, and portfolio review, with no open-source license granted for copying, modification, redistribution, or production/commercial use. Because all rights are reserved, third-party pull requests cannot be merged without an explicit contributor agreement or future relicensing. See [`LICENSE`](./LICENSE) and [ADR 0002](./docs/adr/0002-all-rights-reserved-source-available-license.md) for full details.
