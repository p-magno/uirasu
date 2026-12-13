# 0045. Storefront and Tracked Links on a Cloudflare Worker with D1

- **Date:** 2026-12-12
- **Status:** Accepted

## Context

The owner wants a public web Storefront (current offers plus a link-in-bio page for social profiles) and links that count clicks. The engine runs on the owner's PC, which sleeps at night; GitHub Pages terms forbid sites primarily aimed at commercial transactions and require a public repository on the free plan.

## Decision

1. One **Cloudflare Worker** with a **D1** database (free tier) serves:
   - the **Storefront**, built at each visit from the Offers the engine pushes, so an Offer the engine marks as ended disappears at the next visit. The engine marks an Offer as ended from an official API re-check, from an edit or a sold-out comment on the source post, or when a default validity for flash deals runs out; each Offer shows how long ago it was posted;
   - the link-in-bio page;
   - **Tracked Links** such as `/<store>/<code>`: each click records Destination, Offer and time, then redirects (HTTP 302) to the **Affiliate Link**.
2. The engine pushes Offers and removals through an authenticated endpoint (secret in the private deployment) via the Egress HTTP Gateway.
3. A store whose link rules do not accept a redirect through the owner's domain keeps its own short link with an **Attribution Tag** (ADR 0046); each program's linking rules are read before its links go through the Worker. Amazon comes first: its Associates FAQ forbids sending visitors to Amazon without a click on the owner's page, and whether a branded redirect counts as hiding the destination is not settled, so Amazon keeps its own links until its rules are read.

**User rationale:** The owner chose a Worker with D1 because the Storefront stays current and online even when the PC is off, ended offers vanish without waiting for a rebuild, and the same place counts clicks from every store in real time, which the tangara A/B test needs. A static site would show ended offers until the next rebuild, GitHub Pages is barred by its terms, a page served by the PC goes down when it sleeps, and a link-in-bio service offers no storefront. Using each store's own short link only where its rules require keeps the program accounts safe.

## Considered Options

- **Static site on Cloudflare rebuilt every 15–60 minutes:** simplest, but lags behind flash deals.
- **GitHub Pages:** familiar, but against its terms for this use and needs a public repository.
- **Page served by the PC through a tunnel:** always fresh, but offline when the PC sleeps and exposes the machine.
- **Ready-made link-in-bio service:** no code, no storefront.
- **Third-party URL shortener:** ready dashboard, but free tiers cap links and clicks and the data sits with a third party.

## Consequences

- Published Tracked Links depend on the Worker staying up; the code is small and covered by tests and a smoke check.
- A domain of the owner's is recommended for trust (a free `workers.dev` subdomain works meanwhile).
- New skills: Worker runtime, D1, authenticated push API.
