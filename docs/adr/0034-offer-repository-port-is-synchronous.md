# 0034. The Offer Repository Port Is Synchronous

- **Date:** 2026-12-12
- **Status:** Accepted
- **Decides:** #25

## Context

The `OfferRepository` keeps the Offers already seen and where each was published, so a post is not processed twice and a Phase 2 edit (ADR 0008) or a later Great Deal (ADR 0030) finds the messages to update. It lives in the same local SQLite file as the price history (ADR 0014, ADR 0029).

## Decision

`OfferRepository` is a synchronous `Protocol`, like `PriceHistoryRepository` (ADR 0029): storing an Offer, reading it back, and recording its publications return directly, without `await`.

**User rationale:** The owner chose a synchronous port (l1) over an asynchronous one (l2) for the same reason as the price history: the same local SQLite file answers in milliseconds, so the code and the tests stay direct, and both repositories work the same way. Moving them to a database on the network is the moment to change the ports.

## Considered Options

- **Asynchronous port:** ready for a remote database, but different from the price history and with `await` in every place that handles Offers.

## Consequences

- An in-memory adapter serves the offline demo (#27) and the contract tests; the SQLite adapter comes with #31.
