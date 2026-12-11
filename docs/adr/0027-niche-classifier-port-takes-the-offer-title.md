# 0027. The NicheClassifier Port Takes the Offer Title

- **Date:** 2026-12-11
- **Status:** Accepted
- **Decides:** #20 (the port signature ADR 0008 left open)

## Context

ADR 0008 places niche classification behind a `NicheClassifier` port with three stages: deterministic TOML rules (`v0.1.0`), a locally trained text model (`v0.3.0`, ADR 0019), and an LLM outside the critical path (ADR 0020, through the asynchronous `AsyncEnricher`, not this port). It did not decide what the port receives from an **Offer**.

## Decision

`NicheClassifier.classify(title: str) -> NicheAssignment`: the port receives only the **Offer** title and returns the assigned **Niche** (or `uncategorized`) with the rule that decided it.

**User rationale:** On 2026-12-11 the owner chose the title only (d1) over the whole Offer (d2), without stating a reason. The reason below was inferred by the assistant and can be corrected by the owner: the title is everything the decided stages use (keyword, brand, and exclusion rules, and a TF-IDF text model), so the port stays as small as the current need, tests need only a string, and widening it later is cheap while there is a single implementation.

## Considered Options

- **The whole Offer (title, store, price, URL, coupon):** would allow store-aware rules and richer models later (for example telling a PC power supply from a decorative fountain by the store), but every caller and test would build a full Offer and the port would carry fields no stage uses today.

## Consequences

- Rules and models can only use the words of the title; store- or price-aware niche rules would need a new decision that widens the port.
- Changing the signature is a local change while `RuleNicheClassifier` is the only implementation.
