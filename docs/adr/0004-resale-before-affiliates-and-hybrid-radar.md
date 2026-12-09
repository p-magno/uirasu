# 0004. Resale Radar Before Affiliates and Hybrid Opportunity Detection

- **Date:** 2026-12-09
- **Status:** Accepted

## Context

Monetizing through affiliate links requires building an audience first and waiting 30–60 days for commission payouts, whereas personal physical resale of steeply discounted products generates immediate value and helps build initial working capital. Under Brazilian jurisprudence (STJ REsp 1.794.991), retailers may cancel obvious pricing errors if notified promptly, so reselling before physically receiving the item creates legal and financial risk.

## Decision

1. **Resale radar precedes affiliate monetization:** All initial domain evaluation, alerting, and filtering capabilities prioritize detecting **Resale Opportunities** for personal purchase before building affiliate link-generation adapters.
2. **Hybrid resale detection model:** Flag an **Offer** as a **Resale Opportunity** via two complementary mechanisms:
   - **Curated Watchlist with Net Margin (`v0.1.0`):** Match offers against **Curated Items** configured with expected resale value, shipping, and marketplace fees, computing exact **Net Margin** (using `Decimal`, never floating point) and alerting when minimum absolute and/or percentage thresholds are exceeded.
   - **Historical Price Anomaly & Continuous Product Discovery (`v0.2.0`):** Continuously record every **Discovered Product** seen across Telegram channels and other sources into a price-history store, and flag steep statistical drops below a product's clean historical baseline even when the item was not previously curated.
3. **Physical-receipt rule reflected in alerts:** Resale and pricing-error alerts explicitly reinforce the operational rule of never listing or pre-selling an item before physical delivery.

**User rationale:** Build working capital through resale before depending on affiliate audience growth, while combining high-precision curated margin alerts with automatic discovery of new products and anomalous drops appearing in monitored channels.

## Considered Options

- **Curated watchlist with Net Margin only:** Rejected as the sole long-term model because high-margin opportunities on newly surfaced products in Telegram channels would be missed.
- **Historical price anomaly detection only:** Rejected because it requires weeks/months of clean history before delivering value, risks false positives from noisy titles, and ignores real resale liquidity and marketplace fees.
- **Affiliates before resale:** Rejected because affiliate payout delays and minimum-sales thresholds (e.g., Amazon Creators API) make resale the faster first milestone.

## Consequences

- Curated Net Margin evaluation ships immediately in `v0.1.0` as pure, deterministic domain logic with zero database dependency.
- Historical anomaly detection and automated tracking of **Discovered Products** follow in `v0.2.0` once SQLite price history is introduced.
- Monetary math strictly uses `Decimal` paired with currency (`Money`) to avoid rounding errors.
