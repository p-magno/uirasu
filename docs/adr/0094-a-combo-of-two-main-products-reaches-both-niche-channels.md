# 0094. A Combo of Two Main Products Reaches Both Niche Channels

- **Date:** 2026-12-21
- **Status:** Accepted
- **Amends:** ADR 0008 (one Niche per Offer)
- **Keeps:** ADR 0027, ADR 0053, ADR 0063, ADR 0071

## Context

ADR 0008 gives each Offer one Niche, so a bundle such as "Tablet e notebook"
reached only the channel of the higher priority. The owner decided, in his words:
"Tablet e notebook sendo um combo, acredito que seja válido mandar para os dois
canais." His criterion for telling a second main product from a bonus: "Quem está
comprando um mouse levaria um notebook também? Ou quem está comprando um notebook
levaria um mouse também?" The main item is the one the shopper goes out to buy;
what is taken along is the bonus.

**User rationale:** a combo of two main products is relevant to the followers of
both channels.

## Decision

A title is a combo only when all of these hold:

- it is exactly two sides joined by "e", "+" or "&";
- each side starts with a `combo_keywords` entry of its Niche (an optional leading
  "kit" or "combo" is skipped), and the two Niches differ;
- no exclusion of either Niche applies, ignoring the words that name the other
  product;
- nothing marks a bonus, a compatibility or a two-in-one ("com", "c/", "para",
  "p/", "brinde", "grátis", "incluso", "acompanha", "2 em 1" and the like).

`combo_keywords` is a new optional key of `niches.toml`: the keywords a shopper
goes out to buy. The example taxonomy lists them for notebooks, tablets and
phones. A taxonomy without the key behaves as before. The `NicheClassifier` port
keeps its signature (ADR 0027); the assignment carries the second Niche in `also`.

The Router applies the rules of both Niches. The guards stay:

- a Single-Channel Store still reaches one third-party channel, the first in rule
  order (ADR 0063);
- a great-deals-only rule still takes only Great Deals, and once;
- a channel reached by both Niches, under one Destination id or two with the same
  publisher and target, receives the Offer once;
- a Source that is not eligible for republication reaches no third-party channel: a
  monitored Telegram Source is eligible unless it is turned off, and every other
  Source has to opt in (ADR 0044).

The owner decided the behaviour. The recognition rules and the `combo_keywords`
key were chosen by the implementer and are pending his review.

## Considered Options

- **A list of main products in the code:** no configuration change, but it breaks
  ADR 0025, where Niche words live only in `niches.toml`.
- **A flag for a whole Niche:** shorter, but the phone Niche also holds
  accessories such as smartbands, which are taken along.
- **Any two Niches matched in one title:** finds more combos, but sends "Notebook
  e mouse" and accessory titles to the wrong channel.

## Consequences

- A private taxonomy must add `combo_keywords` for combos to be recognized.
- Missing a combo is preferred to a wrong second channel: brand names ("iPad",
  "MacBook"), a side that starts with a brand and titles with "com" are not combos.
- An accessory title that reads "notebook e tablet X", with X in no exclusion,
  would be taken for a combo.
- The message is the same in both channels and carries the tag of the first Niche.
  Watch Rules, subscriber watches and Perks still use one Niche.
