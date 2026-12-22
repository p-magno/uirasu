# 0108. A Failed Offer Outbox Write Is Skipped, with an Operational Alert

- **Date:** 2026-12-22
- **Status:** Accepted
- **Decides:** the policy asked in #252
- **Relates to:** ADR 0036, ADR 0054, ADR 0063, ADR 0072, ADR 0074, ADR 0091

## Context

The Offer Outbox Publisher (ADR 0091) refuses to write to a file that ends in a cut line
(`OfferOutboxDamagedError`), and any write can meet a full disk, a missing drive, or a missing
permission (`OSError`). Until now both left the engine: the runner logged `event failed` and the pass
of that Source stopped. One file that only the video project reads could hold back every channel.

`TimeoutError` and `ConnectionError` are `OSError`s, and the `RetryPolicy` treats them as transient.
An edit of a publication that is no longer in the file raised `PublicationNotFoundError`, which the
engine does not isolate, so clearing the file by hand would also stop the channels.

## Decision

1. **Skip only the failed write and alert the operator.** The other Destinations continue.
2. **A skip is a rejection the engine already isolates.** `uirasu.ports.publisher` gains
   `DeliverySkippedError`, a subclass of `MessageRejectedError`: not retried, no publication
   recorded, the next Destination goes on (ADR 0072). `OfferOutboxPublisher` raises it, chained to the
   original error, for `OfferOutboxDamagedError` and `OSError` in `publish` and in `edit`. An
   unreadable line found while looking for a revision is damage too.
3. **ADR 0072 stays as it is for channels.** Its item 5 says configuration and permission failures
   raise and stop the runner, because a channel that cannot be reached is an outage. The Offer Outbox is
   a side file, not a channel: only its own disk and damage failures are skipped, and never without an
   alert. A target too long for a publication id is a configuration error and still raises.
4. **An edit of a publication that left the file is both** a `DeliverySkippedError` (the engine goes on)
   and a `PublicationNotFoundError` (the port contract is unchanged).
5. **One operational alert per file per 60 minutes** through `OpsAlertPort` (ADR 0074): what failed, that
   the channels continue, how many writes were skipped since the last alert, and what to do. A successful
   write ends the 60 minutes. Two spellings of one path are one file, and each skipped write is counted
   by exactly one delivered alert. The alert names only the file, never its full path, the title, or the link.
   An alert port that fails, raises, or takes more than 10 seconds never breaks the delivery. Every skip
   is also logged, with or without an alert port.
6. **The alert port is an optional attribute of the Publisher** (`alerts`), set by the caller after the
   entry point is loaded, because the factory takes no arguments.

**User rationale:** The owner chose this option on 2026-12-22; no reason was recorded.

## Considered Options

- **Skip the failed write and alert (chosen).**
- **Retry a few times, then stop:** a short disk problem could heal by itself, but a cut line never does,
  and the channels would still stop in the end.
- **Stop, as today:** the failure cannot be missed, but a side file takes every channel down.

## Consequences

- An **Offer** whose line was skipped has no recorded publication for the Offer Outbox, so a replay of the
  post writes the missing line and sends nothing twice to the channels.
- A **Coupon** or a **Perk** that reached a channel is not published again by the engine on a replay, so
  its skipped line stays missing. A skipped **edit** is not repeated either: the file keeps the previous
  revision until the publication is edited again. The alert is what tells the operator.
- The file is still never repaired by the program: the operator removes the damaged line by hand.
- Without an alert port the skip is only logged. The private deployment sets `alerts` before an Offer Outbox
  Destination goes into a real configuration; this decision does not turn one on.
- Without the delivery queues, the first skip of a file may hold the next Destination for up to 10 seconds
  while the alert is sent, at most once per 60 minutes unless a write succeeds in between.
