# 0046. Per-Channel Commission Attribution with Attribution Tags and Report Import

- **Date:** 2026-12-12
- **Status:** Accepted

## Context

Each affiliate program reports clicks and commission only in its own dashboard, and only per tag the affiliate chose. The owner wants to compare channels (Telegram, WhatsApp, Storefront, Buffer networks, tangara videos).

## Decision

1. Every **Affiliate Link** carries an **Attribution Tag** naming its **Destination** (Shopee sub-IDs, Amazon tracking IDs, AliExpress tracking IDs, Awin `clickref`, Mercado Livre labels).
2. Commission reports are imported into the engine's SQLite store: Shopee, Awin and AliExpress through their official APIs; Amazon (and any program without an API) from the CSV the owner downloads monthly into a watched folder.
3. The dashboard (ADR 0047) joins clicks (ADR 0045) and commissions by Destination, Offer, Niche and day.

**User rationale:** The owner wants to know which channel pays without opening five dashboards, and the joined click and sales data later trains the learned Offer Score (ADR 0048). Tags alone would leave the numbers scattered across store sites, and clicks alone do not show sales.

## Considered Options

- **Attribution Tags only, reports read on each store's site:** almost no code, numbers scattered.
- **Clicks only:** simplest, but a click is not a sale.

## Consequences

- One importer per program behind a port; Amazon stays manual once a month.
- Commissions arrive 30–60 days after the sale, so recent days always look incomplete; the dashboard marks them.
