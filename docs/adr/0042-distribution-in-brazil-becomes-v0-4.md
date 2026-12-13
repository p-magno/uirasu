# 0042. Distribution in Brazil Becomes v0.4.0

- **Date:** 2026-12-12
- **Status:** Accepted
- **Amended by:** ADR 0052
- **Amends:** ADR 0010

## Context

ADR 0010 cut four releases: `v0.1.0` core, `v0.2.0` price history and gateway, `v0.3.0` official APIs and affiliates, `v0.4.0` international expansion. The owner now wants the engine to reach Brazilian audiences everywhere they are (WhatsApp, a web storefront, other social networks), to measure clicks and commission per channel, and to rank offers with a score. The sister project tangara needs the score and the tracked links for its first live test.

## Decision

1. A new **`v0.4.0` — Distribution in Brazil** follows `v0.3.0` (affiliates). It holds: more affiliate programs (ADR 0043), the storefront and tracked links (ADR 0045), per-channel commission attribution (ADR 0046), the private dashboard (ADR 0047), the Offer Score (ADR 0048), offer images and cards (ADR 0049), the Buffer publisher (ADR 0050) and the WhatsApp delivery once decided.
2. The international expansion of ADR 0010 becomes **`v0.5.0`** without other changes.

**User rationale:** The owner wants affiliate income in Brazil, and the tangara live test, as early as possible; international expansion can wait one release. Keeping international first would leave the Brazilian audience waiting, putting everything inside `v0.3.0` would overload a release that already had ten open issues on 2026-12-12, and waiting for resale capital (ADR 0004) would delay the first affiliate income.

## Considered Options

- **New `v0.5.0` after the international release:** ADR 0010 untouched, but Brazil waits.
- **Everything inside `v0.3.0`:** no new milestone, but `v0.3.0` would rarely ship on time.
- **Only after resale capital exists:** honors ADR 0004 literally, but delays affiliate income.

## Consequences

- Milestones, specs and issues are renumbered: the current `v0.4.0` issues move to `v0.5.0`, and a new spec covers `v0.4.0`.
- ADR 0004 still holds: affiliate work keeps following the resale radar already built in `v0.1.0`–`v0.2.0`.
