# 0100. Visual Identity: the Catalogue Offer Card with the Current Harpy

- **Date:** 2026-12-21
- **Status:** Accepted
- **Relates to:** ADR 0009, ADR 0049, ADR 0056, ADR 0066, ADR 0097

## Context

The Offer Card was drawn with neutral placeholders until the owner chose colors, typography, and
logo. The channels already use the harpy eagle. Six card layouts and three new brand marks were
drawn and compared on 2026-12-21.

## Decision

1. The Offer Card follows the **Catalogue** layout: paper ground, the Newsreader serif, thin ink
   rules, square corners, and the harpy with the name on its graphite ground at the top.
2. The logo is the current harpy, unchanged.
3. The highlight color is the logo's emerald, darkened to read on paper.
4. Channel avatars keep the harpy and tell the channels apart with a short word on a band colored
   by subject family.
5. On a card nothing is drawn over the product photo. Photos posted by the publisher keep the
   harpy seal.

The details are in [the design system](../DESIGN-SYSTEM.md).

**User rationale:** The Catalogue card keeps the photo large and the price the biggest thing while
reading like a shop catalogue instead of an advertisement. Keeping the harpy keeps what readers
already recognize, the emerald ties the card to it, and a word on the avatar can be read at the
size the chat list shows.

## Considered Options

- **Five other card layouts of the same round:** bolder or more editorial, but none balanced the
  photo and the price as well.
- **A new brand mark:** a fresh start, but it throws away the recognition of the harpy.
- **The red highlight of the first Catalogue draft:** warmer, but a color the logo does not have.
- **An icon on the avatar instead of a word:** cleaner, but harder to read in the chat list.

## Consequences

- The logo files and Newsreader (OFL) ship with the package.
- DejaVu Sans stays for the characters Newsreader lacks.
- The discount percentage, the section and date, the coupon card, and the card without a photo
  are part of the identity but not of the current card contract; they are not in the code yet.
