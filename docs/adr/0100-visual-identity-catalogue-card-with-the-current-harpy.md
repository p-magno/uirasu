# 0100. Visual Identity: the Catalogue Offer Card with the Current Harpy

- **Date:** 2026-12-21
- **Status:** Accepted
- **Amends:** ADR 0066 (item 4, cards without a photo and for coupons)
- **Relates to:** ADR 0002, ADR 0009, ADR 0049, ADR 0056, ADR 0091, ADR 0097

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
6. The coupon card, the card without a photo, the percentage below the common price, and the
   section and date **extend the existing card contract** (`card_text`, `render_card`,
   `OfferImages`). A store's photo is still used only when the caller gives its program.
7. The dependency audit **ignores one advisory, `GHSA-rr9w-vmjp-9cg9`** (Pillow up to 13.0.0),
   until a release with the fix is out ([issue #259](https://github.com/p-magno/uirasu/issues/259)).
8. The harpy and the name are kept in this public repository, with all rights reserved (ADR 0002).

The details are in [the design system](../DESIGN-SYSTEM.md).

**User rationale:** The Catalogue card keeps the photo large and the price the biggest thing while
reading like a shop catalogue instead of an advertisement. Keeping the harpy keeps what readers
already recognize, the emerald ties the card to it, and a word on the avatar can be read at the
size the chat list shows. Extending the card contract leaves one place to call and brings the
percentage and the section in as well. The audit exception lets the change pass the audit now,
without waiting for the fixed release.

## Considered Options

- **Five other card layouts of the same round:** bolder or more editorial, but none balanced the
  photo and the price as well.
- **A new brand mark:** a fresh start, but it throws away the recognition of the harpy.
- **The red highlight of the first Catalogue draft:** warmer, but a color the logo does not have.
- **An icon on the avatar instead of a word:** cleaner, but harder to read in the chat list.
- **Separate functions for the coupon and for the card without a photo:** the existing ones stay
  untouched, but whoever publishes has to choose which to call, and there are two paths to keep.
- **Those cards in a later pull request:** a smaller change sooner, but no card without a store
  photo until then.
- **Waiting for the fixed Pillow release before merging:** the audit stays whole, but the cards
  wait for it. An older Pillow does not help: every release up to 13.0.0 has the flaw.

## Consequences

- The logo files, Newsreader, and Archivo (both OFL, for the coupon code) ship with the package.
- DejaVu Sans stays for the characters Newsreader lacks.
- Two rules changed: a Promotion without a usable photo now gets a card instead of no image, and
  a Coupon without warnings gets a card. An ended coupon, a warned alert, a Perk, a Possible
  Price Bug, and a personal alert still get none.
- The percentage is written as the engine writes percentages (one decimal place). The date is the
  day the card is made, in São Paulo.
- The `Formatter` sets a median only on Resale Opportunity alerts, which never become cards. No
  Promotion from the engine shows the common price or the percentage until it carries the median.
- The advisory crashes `ImageMath` on a crafted image. The engine does not import `ImageMath`,
  which a test checks, and decodes only JPEG, PNG, and WebP. The exception has to be removed by
  hand when the fixed release is out.
