# Design System

The visual identity of Uirasu ([ADR 0100](adr/0100-visual-identity-catalogue-card-with-the-current-harpy.md)):
a printed shop catalogue with the harpy eagle on top. Light paper, a serif, thin ink rules,
square corners, a large photo, and a price that stands out.

## Logo

The harpy and the name are the current drawing, used as they are.

| File (in `src/uirasu/media/brand/`) | Content |
|---|---|
| `harpy.png` | the head alone, on a transparent ground |
| `wordmark.png` | the name, on the graphite ground |

- Only on graphite `#0D1718`: the head is white and the inside of the eye is transparent.
- Never redrawn, recolored, rotated, stretched, filtered, or given a shadow.
- No vector version exists yet.

## Colors

| Role | Value | Contrast | Used for |
|---|---|---|---|
| paper (`background`) | `#F5F0E6` | | the card |
| sheet (`panel`) | `#FFFDF8` | | the photo plate |
| ink (`ink`) | `#1D1B17` | 15.1:1 on paper | text, price, rules |
| muted (`muted`) | `#575044` | 7.0:1 on paper | store, common price |
| highlight | `#0A6B4A` | 5.8:1 on paper | the discount |
| graphite | `#0D1718` | | header and avatar ground |
| feather | `#CBD4DF` | 12.2:1 on graphite | brand text in the header |
| emerald | `#17B680` | 7.0:1 on graphite, 2.3:1 on paper | the logo; never text on paper |

`CardStyle` holds paper, sheet, ink, muted, and the brand text, which has no default and is given
by the caller.

## Typography

[Newsreader](https://github.com/productiontype/Newsreader), shipped with the engine under the
[SIL Open Font License](https://github.com/p-magno/uirasu/blob/main/src/uirasu/media/fonts/OFL-Newsreader.txt).
It has no `Ω`, `→`, `✓`, or `★`: a text with such a character is drawn whole in
[DejaVu Sans](https://github.com/p-magno/uirasu/blob/main/src/uirasu/media/fonts/LICENSE).

| Text | Style | Threads, Pinterest | X |
|---|---|---|---|
| brand | semibold | 32, down to 24 | same |
| store | italic | 32 | 36 |
| title | medium | 54, down to 40, 3 lines | 58, down to 38, 4 lines |
| price | bold, small raised currency symbol | 176, down to 64 | 168, down to 64 |
| common price | regular | 34 | 34 |
| coupon | semibold, inside a box | 30 | 30 |

## Layout

| | Threads | Pinterest | X |
|---|---|---|---|
| Pixels | 1080 × 1350 | 1000 × 1500 | 1600 × 900 |
| Side margin | 60 | 60 | 72 |
| Header height | 150 | 160 | 128 |
| Arrangement | photo above text | photo above text | photo (700 wide) beside text |

- Header: graphite band; harpy at 78% and name at 50% of its height, on the left; brand text on
  the right.
- A 2 px ink rule under the header and, on the portrait formats, one above the text.
- Photo plate: 2 px ink border, 18 px inside. It takes the photo's own white when the photo has
  white edges.
- No rounded corners, shadows, gradients, or emoji.

## Photo

- Whole, in its own proportions, never cropped, at most doubled.
- Nothing over it: no price, badge, logo, or filter on a card.
- A card is made only for a program whose rules allow editing its images (ADR 0049). Otherwise
  the image goes out as it came.
- Photos posted by the publisher, outside the engine, carry the harpy seal.

## States of the card

| State | What changes |
|---|---|
| no common price | the line goes away and the coupon moves to the left |
| no coupon | no coupon box |
| long title | the type shrinks, then the last line ends with an ellipsis |
| large price | the number shrinks; no digit is ever cut |
| tall, wide, or small photo | fitted inside the plate |
| a fact that does not fit, a warning, a picture under 300 px | the plain image, no card |

## Content rules

- Only facts of the Offer: title, price, store, coupon, and the common price (the recent median)
  when the price is below it. No slogans, urgency, or invented "was" price.
- No advertising label: the notice lives in the channel description (ADR 0097).
- Stores appear as text, never as their logos.

## Channel avatars

The engine does not draw avatars. 640 × 640, the harpy on graphite and, from 380 px down, a band
in the color of the subject family with a short word in graphite. The general channel is the
harpy alone.

| Family | Band |
|---|---|
| general and coupons | `#17B680` |
| computing | `#86B7FF` |
| phones and audio | `#FFB347` |
| games and reading | `#FF8375` |
| home | `#D3E05E` |
| personal care, groceries, and pets | `#F3A0D2` |

## Not drawn yet

The discount percentage in the highlight color, the section and date in the header, the coupon
card, and the card for a post without a photo. Each needs a change to the card contract.
