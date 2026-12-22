# 0044. Monitored Telegram Channels Are Eligible for Public Republication, Facts Only

- **Date:** 2026-12-12
- **Status:** Accepted
- **Amends:** ADR 0006 (item 4 default)
- **Amended by:** ADR 0109 (item 2, the public title)

## Context

ADR 0006 item 4 keeps third-party curated channels off public republication unless each Source opts in. The owner considers the monitored Telegram channels fully permitted sources and adds two more channels to the private collector; their names, like the rest of the channel list, stay in the private repository (ADR 0001).

## Decision

1. Every monitored Telegram channel is eligible for `third_party` publication. ADR 0006's per-source switch stays, so one channel can be turned off.
2. **Facts only:** a republished Offer reuses the facts of the source post (product, price, coupon, conditions). Text and images are always the engine's own (Formatter, ADR 0049); the link is always the **Canonical URL** passed through the owner's **Affiliator**.
3. **Source quality is judged by provenance, not by survival:** deals are flash deals, so "how many offers still work" says little. The engine keeps investigating where each channel's data comes from (who posts first, who repeats whom and how many seconds later, which store channels or tools feed it), as in the 16/11/2026 study, and reports it per Source.

**User rationale:** The owner treats the deals in the monitored Telegram channels as fully permitted and wants them in his public channels. He rejected "offers that still work" as the quality test because flash deals end within minutes, and wants instead to keep investigating the real origin of each channel's data. Reusing only facts keeps the posts his own.

## Considered Options

- **Keep the ADR 0006 default (third-party channels off public republication):** least exposure, but the best-performing deals would stay private.
- **Judge sources by how many of their offers still work later:** easy to measure, but meaningless for flash deals.

## Consequences

- A provenance report per Source (first-poster rate, copy delays, inferred upstream) becomes an issue.
- Copying a source post's text or photo stays forbidden; facts such as prices are not protected, the wording and images are.
