# 0007. Cascading Product Key Identity and Planned EAN/GTIN Evolution

- **Date:** 2026-12-09
- **Status:** Accepted

## Context

Accurate deduplication, historical price baselines, and anomaly/bug detection depend on knowing when two **Offers** refer to the same **Product**. Comparing raw offer titles alone frequently merges distinct hardware tiers or capacities (e.g., `500GB` vs `1TB` SSDs, or base vs `Ti` GPUs), corrupting price history. Conversely, not every incoming message contains an expanded store link or barcode.

## Decision

1. **Cascading `ProductKey` value object (`v0.1.0`):** Resolve each **Offer**'s **Product Key** in priority order:
   - **Primary — Retailer native identifier:** Extract the store-specific product identifier from the **Canonical URL** (e.g., Amazon `ASIN`, Mercado Livre `MLB*`, Shopee `shop_id/item_id`, or store SKU/product ID on regional retailers).
   - **Fallback — Normalized title signature:** When no native store ID is available, compute a deterministic normalized signature from the title (diacritic stripping, noise removal, preserving model numbers and capacity tokens).
   - **Manual cross-store linking for curated resale:** **Curated Items** may bind multiple store keys and aliases to one logical item so resale margin evaluation works across retailers.
2. **Planned cross-store unification via EAN/GTIN (`v0.3.0`+):** Keep `ProductKey` extensible so a higher-precedence cross-store layer (using official EAN/GTIN barcodes returned by retail APIs, and optionally semantic matching evaluated against labeled benchmarks) can unify identical physical products across stores once official APIs are integrated.

**User rationale:** Achieve high precision immediately wherever store IDs exist, degrade gracefully on linkless text posts, and intentionally pave the path toward cross-store EAN/GTIN unification in a later release without delaying `v0.1.0`.

## Considered Options

- **Title similarity matching only:** Rejected because e-commerce titles vary heavily and conflating closely named SKUs poisons historical baselines and causes false resale/bug alerts.
- **Cross-store EAN/GTIN and embedding-based entity resolution from `v0.1.0`:** Rejected for initial delivery because Telegram posts rarely contain EANs and adding embedding/AI infrastructure before the core engine exists inflates `v0.1.0` scope.

## Consequences

- Deduplication uses `(ProductKey, Money, time_window)` while price history indexes by `ProductKey`.
- Non-curated products start with per-store price histories until the EAN/GTIN unification layer is added in `v0.3.0`+, which also naturally isolates store-specific shipping/pricing behavior early on.
