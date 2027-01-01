# Architecture & Roadmap

Uirasu follows a hexagonal (ports-and-adapters) architecture designed to keep domain rules pure, deterministic, and independent of external I/O or private operational data.

## Hexagonal Flow

The pure domain core (`src/uirasu/domain/`) uses standard-library `dataclasses`, `Decimal`, and `typing.Protocol` ports, while edge adapters handle TOML configuration validation with Pydantic v2, persistence, HTTP egress, and external plugins ([ADR 0001](adr/0001-public-private-boundary-and-entry-points.md), [ADR 0013](adr/0013-dataclass-core-and-pydantic-at-the-edges.md)):

```text
Permitted Sources (official APIs, ExampleSource, or private entry_points plugins)
        │
        ▼
┌──────────────────────────────────────────────────────────────────────┐
│                         Pure Domain Core                             │
│                                                                      │
│  OfferNormalizer ──► CanonicalUrl + ProductKey ──► Deduplicator      │
│         │                                                            │
│         ├──► NicheClassifier (TOML rules; optional ML in v0.3.0)     │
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

## Key Architectural Boundaries

- **Public/private extension seam:** External sources, publishers, and affiliators register via standard Python `entry_points` groups (`uirasu.sources`, `uirasu.publishers`, `uirasu.affiliators`), keeping private channel identifiers, credentials, and watchlists out of the public engine ([ADR 0001](adr/0001-public-private-boundary-and-entry-points.md)).
- **Compliance & safety invariants:**
  - Only permitted sources and a legitimate Egress HTTP Gateway (`aiohttp` + `protego` `robots.txt` compliance) are allowed — never 403, anti-bot, or CAPTCHA circumvention ([ADR 0003](adr/0003-permitted-sources-and-legitimate-egress-gateway.md), [ADR 0015](adr/0015-aiohttp-and-protego-for-the-egress-gateway.md)). How the gateway works, what it guarantees, its metrics, and how to inspect it with a local `mitmproxy` are on the [Egress HTTP Gateway](egress-gateway.md) page.
  - `personal` **Destinations** are structurally blocked from invoking any **Affiliator**, eliminating self-referral violations ([ADR 0006](adr/0006-canonical-url-and-affiliator-self-referral-guard.md)).
  - `Possible Price Bug` offers are isolated from historical baselines and tagged with cancellation/receipt warnings; a `Promotion` whose price alone looks like a mistake is isolated too and gets the warning, with the same Destinations ([ADR 0117](adr/0117-price-bug-warning-and-per-store-ceiling.md)); `caution` sellers are suppressed from resale opportunities ([ADR 0005](adr/0005-promotion-vs-price-bug-and-seller-reliability.md)).
- **Two-Phase Publication:** Immediate deterministic alerts (`Publisher.publish`) followed by asynchronous in-place enrichment (`Publisher.edit`) keep deal alerts low-latency without blocking on slower AI or history lookups ([ADR 0008](adr/0008-niches-two-phase-publication-and-ai-training-track.md)).

## Incremental Release Roadmap

Uirasu is structured into five incremental milestones ([ADR 0010](adr/0010-incremental-release-cuts-and-international-expansion.md), [ADR 0042](adr/0042-distribution-in-brazil-becomes-v0-4.md)):

| Milestone | Scope | Status |
| --- | --- | --- |
| **`v0.1.0`** | Engineering quality pipeline, pure domain core (`Money`, `Market`, `CanonicalUrl`, `ProductKey`, `Niche`, `SellerReliability`, `NetMargin` radar, self-referral guard), core ports, `entry_points` discovery, and zero-credential offline demo | Released as `v0.1.0` |
| **`v0.2.0`** | SQLite price history with numbered `PRAGMA user_version` migrations, continuous `Discovered Product` tracking, historical anomaly detection, and legitimate Egress HTTP Gateway (`aiohttp` + `protego`) | Core done (in `v0.1.0`); embeddings and gateway docs pending |
| **`v0.3.0`** | Official retail/affiliate APIs, EAN/GTIN identity, optional local embeddings, supervised ML, async LLM enrichment with model router/cache/budget guard, read-only MCP assistant, OpenTelemetry `TelemetryPort`, and gated `Affiliator` | In progress (EAN/GTIN identity done) |
| **`v0.4.0`** | Distribution in Brazil: more affiliate programs, Telegram sources with provenance, Perks, Storefront and Tracked Links, per-channel commission, private dashboard, Offer Score, Offer Cards, Buffer | Specified & planned |
| **`v0.5.0`** | International expansion (`PT`, `EU`, `US`), non-Telegram publishers starting with Discord webhooks, and multi-handle `(Market, Niche)` routing | In progress (RSS/Atom feed Source done) |

## Engineering Quality Pipeline

Every milestone builds on deterministic automated quality controls:

- **Packaging & tooling:** Python 3.11+, `hatchling`, and `uv` ([ADR 0011](adr/0011-packaging-hatchling-and-uv.md)).
- **Linting, tests & coverage:** `Ruff` (lint + format), `pytest`, `Hypothesis` property tests, `coverage.py` XML reports, and SonarQube Cloud quality gate scoped to `src/uirasu`.
- **Resilience & security:** `pip-audit`, Dependabot, `mutmut` mutation testing (>=70% domain / >=50% non-domain), and hand-crafted sabotage tests on critical financial and compliance invariants.
- **Documentation & delivery metrics:** Strict MkDocs Material site (`mkdocs build --strict`) and monthly GitHub DORA metrics, published on the [DORA Metrics](metrics/dora.md) page ([ADR 0012](adr/0012-monthly-dora-metrics-from-github.md)).

## Subscriber watch suggestions

Design approved for #207 and #208. Implementation is pending. See
[ADR 0080](adr/0080-guided-and-command-watch-setup.md) and
[ADR 0081](adr/0081-evidence-backed-watch-suggestions.md).

```text
Observed offers → product identity → comparable variants → promotion-day aggregates
                                                                   ↓
Command / button / visual client → editable watch draft → suggestion lookup
                                                                   ↓
Existing filters ← preview and confirm selected alternatives ← evidence
       ↓
Owner-scoped watch → match future offers → deduplicate per recipient → alert
```

### Building comparable evidence

1. Work from permitted observations before editorial routing. Resolve product keys
   using ADR 0007. Keep brand, family, edition, color, size and category distinct.
   A retailer ID may identify a listing without establishing its color. Record
   provenance for each match. Ask for clarification when aliases are ambiguous.
2. Separate appearances from verified price drops. Use only earlier observations
   for the same variant, market, currency and applicable conditions. Exclude
   incomplete ads, suspected price errors and unrelated coupons. Avoid inferring
   a promotion solely from a post. Apply [ADR 0083](adr/0083-watch-price-evidence.md)
   to each observation. Require a drop of at least 25% from the clean median
   for the same Product Key over the preceding 90 days. Abstain when fewer
   than the configured minimum samples qualify (three by default).
3. Count at most one promotional day per variant and market per day. Reposts and
   repeated observations of an unchanged campaign must not create new events.
   Track coverage gaps separately. Compare candidates on common observed days,
   respecting the shopper's size, ceiling and exclusions.
4. Maintain incremental summaries with a checkpoint. Replay safely after retries,
   rebuild affected days after corrections and expose only complete versions.
   Lookup should read a summary, without scanning raw history on each keystroke.

### Preview, consent and delivery

For example, a shopper requests a white sneaker, size 42, with a price ceiling.
Extract editable fields. A black-and-white variant of the same model can be offered
when its identity and constraints are verified. A similarly named different model,
an accessory or a color inferred only from a numeric URL parameter must not qualify.
Compare variants over **45 days** initially and make this window selectable later.
Show each equivalent item's median, minimum and observation count separately.
Changing the window affects the summary and ranking only. Each historical drop
still uses its own preceding 90 days, including evidence before the display window.

The proposed pilot requires at least 14 shared covered days and three
promotional days for a candidate. Show up to three candidates ordered by promotional
days and then recency. These are calibration values, not measured results.

Return the interpretation, date range, comparable days, evidence and draft revision.
If evidence is sparse, stale or unavailable, explain why and keep manual setup usable.
Only an explicit acceptance adds a variant. Match the original **or** the selected
variant while applying the same shared constraints. Preserve the original when an
alternative is removed. Count the selection as one family watch. Validate ownership,
quota and draft revision again on save. Replaying a confirmation must not duplicate
a watch. Overlapping matches produce one notification per recipient and offer.

### Boundaries and evaluation

Uirasu owns watch state. The storefront can expose public catalog summaries.
Do not replicate private subscriber queries into public analytics. An offline
engine must not appear to have activated a pending watch. The standalone client
reuses the same operations. Keep suggestion failures isolated from manual setup
and editorial delivery.

Evaluate historical examples without future observations. Include different product
families with identical color names, missing sizes, duplicated campaigns, stale
summaries, partial collection outages, concurrent saves and cross-owner isolation.
Measure family precision among the first three suggestions, abstentions, index lag,
accepted additions, immediate removals and unwanted alerts. Compare reviewed
examples before exposing suggestions to the free pilot. Keep a disable path that
preserves existing watches.
