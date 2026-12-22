# Design System: Offer Card

The visual identity of Uirasu is **not defined yet** (ADR 0009, ADR 0066). This page records the
neutral placeholder the **Offer Card** uses until the owner chooses colors, typography, and logo.

## Colors (placeholders)

| Role | Value | Used for |
|---|---|---|
| background | `#F2F2F2` | the card |
| panel | `#FFFFFF` | behind the product image |
| ink | `#141414` | brand, title, price, coupon |
| muted | `#4D4D4D` | recent median, store, affiliate disclosure |

`CardStyle` holds the colors; the brand text has no default and is given by the caller.

## Typography

DejaVu Sans and DejaVu Sans Bold, shipped with the engine under their
[free license](https://github.com/p-magno/uirasu/blob/main/src/uirasu/media/fonts/LICENSE).

## Sizes

| Channel | Pixels | Layout |
|---|---|---|
| Threads | 1080 × 1350 | brand, image, text |
| Pinterest | 1000 × 1500 | brand, image, text |
| X | 1600 × 900 | brand; image beside text |

Outer margin 64 px. The image is contained, never cropped.

## Content rules

- Only facts of the Offer: title, price, store, coupon, and the recent median when the price is
  below it. No slogans, urgency, or invented "was" price.
- "Link de afiliado" is drawn when the published link is an Affiliate Link.
- A title may end with an ellipsis. A price, coupon, store, or brand is never cut.
- A program whose rules forbid edits gets its image as it came (ADR 0049).
