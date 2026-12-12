# 0035. The Affiliator Port Is Asynchronous

- **Date:** 2026-12-12
- **Status:** Accepted
- **Decides:** #25

## Context

An `Affiliator` turns a **Canonical URL** into an **Affiliate Link** for third-party Destinations (ADR 0006, `v0.3.0`). Some programs build the link locally (an Amazon tag, an Awin deeplink); Shopee generates it through a call to its API.

## Decision

`Affiliator.affiliate(url)` is asynchronous and returns an `AffiliateLink`. The self-referral guard stays in the domain: `link_for(destination, url, affiliate_link)` refuses an Affiliate Link for a `personal` Destination, and `publishable_link(destination, url, affiliator)` is the one place that calls an Affiliator, only for `third_party` Destinations, so a personal Destination never passes through one.

**User rationale:** The owner chose an asynchronous port (m1) over a synchronous one (m2) because Shopee builds its Affiliate Links through an API call, like the other network ports, while Amazon and Awin answer just as fast through the same port; the self-referral guard keeps working because a personal Destination never calls the Affiliator.

## Considered Options

- **Synchronous port:** simpler, but Shopee links would have to be fetched and stored in advance, or Shopee would be left out.

## Consequences

- `link_for` takes a ready `AffiliateLink` instead of a callable.
- Affiliator adapters (#46) may call their program's API through the Egress HTTP Gateway.
