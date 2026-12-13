# 0006. Two-Stage Link Processing: Canonical URL and Self-Referral Compliance Guard

- **Date:** 2026-12-09
- **Status:** Accepted
- **Amended by:** ADR 0044

## Context

Incoming **Offers** arrive with shortened URLs, campaign query parameters, and third-party affiliate tags. Both deduplication/product identity and safe personal resale require the clean underlying product URL. Later, when public channels or community link-rewriting bots are enabled, the engine must generate the author's own **Affiliate Links** — while strictly preventing self-referral purchases (buying via one's own affiliate link), which violates Amazon, Shopee, and Mercado Livre affiliate program rules and risks account suspension.

## Decision

1. **Stage 1 — URL Canonicalization in the core pipeline (`v0.1.0` / `v0.2.0`):** Every incoming offer URL passes through a canonicalizer that resolves redirects (via the SSRF-safe Egress HTTP Gateway in `v0.2.0`) and strips link shorteners, tracking parameters (`utm_*`, `ref`, etc.), and third-party affiliate tags (`tag`, `promoter_id`, `awinmid`, etc.) to produce a clean **Canonical URL**.
2. **Stage 2 — `Affiliator` port strictly gated to third-party destinations (`v0.3.0`+):** An `Affiliator` port (with one adapter per affiliate program) takes only a **Canonical URL** and returns an **Affiliate Link**.
3. **Domain-enforced self-referral guard:** Every **Destination** is explicitly classified as either `personal` (resale radar) or `third_party` (public channels, community group bots). The routing/publication layer guarantees that `personal` destinations **always** receive the **Canonical URL** and never pass through an `Affiliator`.
4. **Per-source republication policy:** External TOML configuration defines, per **Source**, whether its offers are eligible for `third_party` public publication (defaulting to official APIs, official store channels, and user-submitted links in owned community groups, while keeping third-party curated channels off public republication unless explicitly opted in).

**User rationale:** Prevent affiliate account suspension by enforcing the no-self-referral rule directly in the domain model, reuse URL canonicalization across product identity, personal resale, and future affiliation, and keep the `Affiliator` agnostic to offer origin.

## Considered Options

- **Rewrite every incoming link into an affiliate link unconditionally:** Rejected because clicking one's own affiliate links when buying items for resale risks immediate affiliate account suspension.
- **Never convert links from Telegram sources (official APIs only):** Rejected because it prevents converting links from official store Telegram channels that lack APIs and blocks a future community group link-rewriting bot.

## Consequences

- `CanonicalUrl` becomes a first-class value object in `v0.1.0`, enabling clean retailer ID extraction before any affiliate program is integrated.
- Compliance with affiliate no-self-referral policies is enforced structurally by destination type rather than relying on manual discipline.
