# 0098. A Source May Suggest a Niche

- **Date:** 2026-12-21
- **Status:** Accepted
- **Amends:** ADR 0008 (the Niche comes from the title alone)
- **Keeps:** ADR 0027 (the classifier port takes the title), ADR 0094

## Context

A title can name a product without any word of the taxonomy: a comic by its
title, a running shoe by its model. In a Source that covers one subject, the
Source itself says what the Offer is, but the engine had no way to hear it: the
classifier receives only the title and Routing Rules do not filter by Source.

## Decision

`RawOffer` and `Offer` get an optional `suggested_niche`.

- The engine uses it only when no Niche rule decides (`uncategorized`).
- It applies to Offers and to the alerts built from them, including Watch Rules
  and subscriber watches. Perks ignore it.
- A Niche outside the taxonomy is ignored and logged as a warning; the engine
  keeps running.
- It is stored with the Offer, so a comment, an edit or a restart decides the same
  Niche. A record without the key loads with no suggestion.

The Source decides when to suggest: its own filters stay outside the engine.

**User rationale:** the Source knows where an Offer came from, and one optional
field gives it a public way to say so without exposing the engine's decision.

## Considered Options

- **A `default_niche` key per Source in `sources.toml`:** needs no code in the
  Source, but any filter on top of it would have to become engine configuration.
- **A list of Sources on each Niche in `niches.toml`:** same limit, and the
  Niche's exclusions would also cancel keyword matches.
- **A source-aware classifier port loaded as a plugin:** any future rule would
  fit, but it widens ADR 0027 and adds a new kind of plugin.
- **A hook that rewrites the engine's decision:** the most flexible, and it makes
  the engine's internals a public contract.

## Consequences

- A wrong suggestion reaches a wrong channel; the Source is responsible for
  suggesting only when it is confident.
- A Source that suggests nothing behaves as before.
- Removing the field later is cheap: it is optional and old records still load.
