# 0072. Message Rejected by a Destination

- **Date:** 2026-12-15
- **Status:** Accepted
- **Relates to:** ADR 0008, ADR 0031, ADR 0036
- **Amended:** 2026-12-25 (#279), a message deleted in its channel

## Context

When a Publisher calls a platform API (such as Telegram's Bot API or, later, Discord), a permanent
rejection for one specific message — for example HTTP 400 because a button URL, photo, or payload
was refused for that post — is distinct from both:

- a **transient failure** (`TransportError`, `TimeoutError`, `ConnectionError`), which may succeed
  on retry; and
- a **configuration or permission failure** (unknown channel, missing rights, invalid token), which
  must stop the runner so the operator notices and fixes the deployment.

Before this decision, the `Publisher` port had only `PublicationNotFoundError` for missing edits.
Any per-message 400 raised by an adapter fell into the runner's catch-all `except Exception` and
crashed the entire engine across every channel, causing a restart loop on the same post.

## Decision

1. **Dedicated contract error:** `uirasu.ports.publisher` defines and exports
   `MessageRejectedError(destination_id, reason)` for a Destination refusing one specific message
   in `publish` or `edit`.
2. **No retries:** `MessageRejectedError` is **not** in `TRANSIENT`; `RetryPolicy` does not retry
   a permanent rejection.
3. **Per-destination isolation in the Engine:** when `publish` or `edit` raises
   `MessageRejectedError` for one Destination (offers, watch alerts, coupons, or Phase 2 edits),
   the Engine logs a structured warning (`destination`, `reason`), records a note, does not record
   a publication for that Destination, and continues delivering to the remaining Destinations and
   subsequent events. For Single-Channel Stores (ADR 0063), a rejected delivery does not count as
   already published to a channel.
4. **Runner safeguard:** `run_once` also catches `MessageRejectedError` (incrementing
   `RunReport.rejected`, logging the rejection, and continuing) so a rejected message never crashes
   a Source pass.
5. **Configuration errors still crash:** adapters must **not** wrap configuration, authentication,
   or permission errors into `MessageRejectedError`; those continue to raise and stop the runner.

6. **A message deleted in its channel (amendment, #279):** when `edit` raises
   `PublicationNotFoundError`, the Engine logs a warning with the publication and the Destination,
   records a note, and goes on as it does for a rejected edit. There is nothing left to edit, so the
   edit is not retried and an ended Coupon is still marked as ended. The port contract is unchanged:
   Publishers keep raising `PublicationNotFoundError` for an id they do not know.

**User rationale:** with 20 public channels live, a single rejected message must not take down all
channels or enter a restart loop, while the logs must report the real cause honestly (neither
disguised as a malformed offer nor retried as a network error) and remain reusable across future
publishers such as Discord.

## Considered Options

- **Leave as is (A):** every HTTP 400 crashes the runner and halts all 20 channels until manual
  intervention (rejected: real outage risk in production).
- **Map rejection to `MalformedPostError` in the collector (B):** only changes the collector, but
  misleadingly logs valid offers as malformed posts (rejected: dishonest logs).
- **Map rejection to `TransportError` in the collector (C):** only changes the collector, but wastes
  retries on a permanent 400 and logs it as a network outage (rejected: dishonest logs and wasted
  calls).
- **Add `MessageRejectedError` to the `Publisher` port (D, chosen):** honest contract, per-channel
  isolation, no wasted retries, and reusable for every future Publisher adapter.

## Consequences

- `uirasu.ports.publisher.__all__` gains `MessageRejectedError`; existing Publishers keep working
  unchanged until they adopt it.
- `RunReport` gains `rejected: int = 0` (backwards-compatible default).
- Each Publisher adapter (starting with `bot-promocoes-fontes`, ADR 0014) is responsible for
  distinguishing per-message rejections from configuration/permission errors.
