# 0066. Product Photo from the App's Link Preview

- **Date:** 2026-12-14
- **Status:** Accepted
- **Amends:** ADR 0049 (item 1, stores without an official image source)
- **Amended by:** ADR 0100 (item 4)

## Context

ADR 0049 sends a post with the link and lets the app's own link preview show the store's image, and it downloads nothing from storefronts. The owner wants the product image inside the post itself, with no link preview. To post a photo, the publisher needs the photo before posting. On 2026-12-14 the cover image a product page declares (`og:image`) almost never reached the engine's crawler: some stores answer 403 and others do not serve it. The messaging app's own preview crawler does receive those same images, because the stores offer them for link previews.

## Decision

1. Until an official API delivers the image (ADR 0049), the photo is the one in the link preview that the messaging app itself builds: a private plugin posts the clean link in a private draft channel, reads the preview photo the app attached, posts the Offer with that photo, and deletes the draft. The engine never requests the store page for it.
2. The publisher waits for the photo for a few seconds at most; without it, the Offer is posted as text, so posting is never delayed beyond that limit.
3. The post carries the photo, a caption with the facts (title, price, coupon, store, niche tag, seller, warnings) and a button with the link.
4. Offer Cards for posts without a photo, coupons, Perks and price bugs (ADR 0056) come later, when the owner works on the channels' visual identity.

**User rationale:** This does not work around a store's 403 (ADR 0003): the photo is the one the store itself offers for link previews, fetched by the app as itself. He wants the image in the post without delaying the posts.

## Considered Options

- **Official APIs and the page's cover image read by the engine:** no extra channel, but almost no Offer would have a photo today.
- **Image search on the web:** Google's search API closes on 2027-01-01; Brave's is paid and returns images from any site, sometimes of the wrong product.
- **The source post's photo:** someone else's work, refused in ADR 0049.

## Consequences

- Each Offer may take a few seconds longer to appear, never more than the publisher's limit.
- How the draft channel and the preview reader work is private (ADR 0001); this record keeps only the rule.
