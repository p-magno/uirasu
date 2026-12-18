# 0081. Evidence-backed variant suggestions during watch setup

- **Date:** 2026-12-17
- **Status:** Accepted
- **Decides:** #208
- **Relates to:** ADR 0007, ADR 0029, ADR 0068, ADR 0076, ADR 0080

## Context and decision

A shopper entering a specific variant wants to discover close alternatives that more
frequently go on sale, while preserving the original constraints. Suggest additions
during setup and require a positive choice before broadening a watch. Use editable
attributes, an incremental aggregate and evidence from comparable variants.
See the [system design](../architecture.md#subscriber-watch-suggestions).

## Alternatives and consequences

Manual-only setup misses relevant alternatives. Silent expansion changes the meaning
of the watch. Ranking by post volume rewards repeated ads. Start with deterministic
aliases and a family-level watch, avoiding per-keystroke history scans and new model
dependencies. A curated vocabulary requires maintenance. Sparse data should produce
fewer suggestions. ADR 0083 specifies the observation window and qualifying discount.
Validate the coverage thresholds during the pilot. The design does not change publication routing or authorize purchases.
