# 0048. Offer Score: Weighted Now, Learned Later

- **Date:** 2026-12-12
- **Status:** Accepted

## Decision

1. Each Offer gets an **Offer Score** from 0 to 100, computed as a weighted sum of: discount against the Product's own price history, **Seller Reliability**, commission rate, community signal and store. Weights live in TOML (ADR 0025), and each score keeps its per-criterion breakdown so it can be explained.
2. The score orders the Storefront and chooses which Offers go to limited outlets (WhatsApp, Buffer queues, tangara videos). It does not replace the **Great Deal** rule of the general channel (ADR 0030).
3. Once clicks and commissions (ADR 0046) are enough to train on, a learned score (scikit-learn, ADR 0019) is compared with the weighted one on the same held-out data, and the comparison is published like the benchmark of ADR 0008.

**User rationale:** The owner wants an explainable score from day one, when there is no sales data yet, and a learned score once his own audience's clicks and sales can teach it, with a published comparison. A learned score alone would have nothing to learn from at the start, and an LLM score would cost money per offer, add latency and change between runs.

## Considered Options

- **Weighted sum only:** explainable, tuned by hand forever.
- **Learned only:** needs months of data first.
- **LLM-assigned score:** reads text well, but paid, slow and not reproducible.

## Consequences

- The weights are tuned by hand until the learned model wins the comparison.
