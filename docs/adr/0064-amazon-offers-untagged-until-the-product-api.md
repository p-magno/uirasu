# 0064. Amazon Offers Stay Untagged Until the Product API

- **Date:** 2026-12-14
- **Status:** Accepted
- **Amends:** ADR 0049 (Amazon images)
- **Decides:** part of #42 and #146

## Context

The Amazon Associates rules for Brazil (Operating Agreement of 2025-10-15 and Program Policies of 2026-04-14, read on 2026-12-13) say that a page may show an Amazon price or availability only when it comes from an Amazon display link or the product API, with its date and time beside it, and that the mention must go when the promotion ends. Amazon images must not be cached; an image link may be kept for up to 24 hours. Today the engine publishes Amazon Offers with the price the monitored channel posted and the Canonical URL, without the owner's Associates tag, because there is no Associates account and no product API yet (#42 waits for the sales the API requires).

## Decision

1. Amazon Offers keep going out without the owner's Associates tag, with their Canonical URL, until the Amazon product API (#42) is available.
2. When the API arrives, the Associates tag comes only together with:
   - the price the API returns, shown with its time and date ("preço às HH:MM de DD/MM");
   - an edit of the published message when the Offer ends (Two-Phase Publication, ADR 0008);
   - Offer Cards (ADR 0049) that fetch the Amazon image when the card is rendered and never store it.

**User rationale:** Nothing changes now, and the rules are met as soon as the Amazon tag is switched on.

## Considered Options

- **Tag now and show neither price nor image on Amazon Offers:** commission from now on, but an Offer without a price draws less attention, the Formatter changes, and the price-alert clause may still apply.
- **No Amazon Offers until the API:** no risk, but it drops one of the stores with the most Offers in the channels.
- **Ask Amazon to approve the price-alert clause (y) first, staying untagged meanwhile:** an official answer, but it needs the Associates account and the answer may take long.

## Consequences

- No Amazon commission until #42.
- #146 (Offer Cards) must not store Amazon images.
