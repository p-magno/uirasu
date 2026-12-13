# 0050. Buffer Publisher for Threads, Pinterest and X

- **Date:** 2026-12-12
- **Status:** Accepted

## Context

Instagram and Facebook already receive tangara's videos through Zernio. The owner wants deals on other networks through Buffer, whose free plan allows three channels and ten scheduled posts per channel.

## Decision

1. A `BufferPublisher` behind the `Publisher` port posts to three channels through Buffer's GraphQL API on one free account: **Threads**, **Pinterest** and **X**.
2. One account only: free accounts are never added to raise limits. Offers for these channels are chosen by Offer Score (ADR 0048) to fit Buffer's queue (ten scheduled posts per channel on the free plan).
3. Whether X posting is available on the free plan is confirmed in a quick proof before the adapter is built; if it is not, the third channel is a new decision. ADR 0024's cost gate still applies to the direct X API.

**User rationale:** The owner chose Threads because it grows in Brazil and accepts links, Pinterest because it is built for products and pins keep bringing clicks for months, and X because it has a deal-hunting audience and Buffer reaches it without paying for the X API. Bluesky has a small Brazilian audience and LinkedIn does not suit deals.

## Considered Options

- **Threads, Bluesky and X:** text only, small Bluesky audience.
- **Threads, Pinterest and LinkedIn:** LinkedIn does not suit deals.

## Consequences

- Buffer's REST API ends on 2027-02-01; the adapter uses the GraphQL API from the start.
- `Publisher.edit` is a documented no-op where Buffer cannot edit a published post (ADR 0008).
