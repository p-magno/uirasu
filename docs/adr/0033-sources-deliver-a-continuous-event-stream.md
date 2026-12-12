# 0033. Sources Deliver a Continuous Event Stream

- **Date:** 2026-12-12
- **Status:** Accepted
- **Decides:** #25

## Context

A **Source** (a Telegram channel, an RSS feed, a store API) delivers new posts that carry Offers, and later the comments people write under those posts, which feed the community signal of the general channel (ADR 0030). Telegram pushes updates as they happen; feeds and APIs can only be asked. Price bugs are worth publishing in milliseconds (ADR 0008).

## Decision

The `Source` port exposes `events()`, an asynchronous iterator (`async for event in source.events()`) of **Source events** as they happen: a new post with its raw Offer, or new comments on an earlier post. A Source that can only be asked (RSS, store APIs) asks on its own schedule inside `events()` and yields what it finds, so every Source looks the same to the engine. Leaving the loop ends the stream.

**User rationale:** The owner chose a continuous stream (k1) over periodic batches (k2) and a Source calling the engine (k3) so a price bug posted on Telegram reaches the engine in milliseconds, while feeds and APIs fit the same shape by polling inside their adapters, and the engine keeps control of the pace and of the errors.

## Considered Options

- **Periodic batches (`fetch_new()`):** simplest to test, but every Offer, price bugs included, would wait for the next cycle.
- **The Source calls an engine callback:** as fast as the stream, but each Source would control the pace and the errors, and following an Offer's path would be harder.

## Consequences

- Contract tests drive a Source by iterating its stream and closing it.
- Comments arrive as their own events, linked to the post by `(source, post_id)`, with the post time the community signal needs.
