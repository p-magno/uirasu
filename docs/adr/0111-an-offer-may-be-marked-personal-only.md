# 0111. An Offer May Be Marked Personal Only

- **Date:** 2026-12-22
- **Status:** Accepted; ADR 0114 adds the reason to the message
- **Relates to:** ADR 0006, ADR 0007, ADR 0034, ADR 0063, ADR 0087, ADR 0109

## Context

ADR 0109 keeps an Offer with a doubtful title off every public Destination. Without a way to say so, a
Source could only drop the Offer, and the owner lost the alert and the price.

## Decision

The owner decided on 2026-12-22 that an Offer with a doubtful title reaches only the owner, never the
channels or the Storefront, and that the Offer itself carries the mark.

- `RawOffer` and `Offer` get `personal_only: bool = False`. It is stored with the Offer; a record
  without the key loads as `False`, so no migration is needed. Any other type is a malformed post.
- The guard is `Router.republishes`, next to the republication policy (ADR 0006). It covers the first
  routing, the community signal, retries, a restart and Watch Rules. A Phase 2 edit is refused when a
  Destination became public after the message was sent.
- "Only the owner" means Destinations of `kind = "personal"` in the owner's configuration. A watch
  subscriber is another person and gets nothing (ADR 0087).
- Nothing of a marked Offer goes to the enrichment model.
- For the rest it is a normal Offer: classification, resale, personal Watch Rules and price history.
- The message shows the title as the Source sent it, with no extra notice.

**User rationale:** The owner chose this option on 2026-12-22; no reason was recorded.

## Considered Options

- **A mark on the Offer (chosen):** one optional field, checked in one place. Every step that reaches
  someone without the Router has to respect it too.
- **Two Sources per channel, one public and one personal:** no change in the engine, but every channel
  is configured twice, and the two copies of one Offer compete in deduplication.
- **The Source sends it straight to the owner:** no change in the engine, but the price, the resale
  radar, the retries and the edits are lost, and the Source needs its own way to publish.

## Implementation Details (implementer's choice, not the owner's)

**Deduplication.** An Offer is a duplicate when the same Product at the same price was admitted less
than a window before (ADR 0007). Marked Offers now have their own admissions:

- a marked Offer is a duplicate of any admission, public or marked;
- a public Offer is a duplicate of public admissions only, so a good title that comes after a doubtful
  one is still published on the channels.

In SQLite the marked admission is a row of the same table under a prefixed product key, which survives
a restart without a migration.

**No second message to the owner.** When the public Offer comes after its marked twin, it takes over the
twin's messages of the same kind in the personal Destinations: the owner is not told again, and an edit
gives that message the good title. A Destination that did not get the marked one, or got another kind of
alert, receives the public one.

A message that was taken over belongs to the public post. An edit of the marked post leaves it alone, or
it would write the doubtful title back. This includes an edit that says the Offer ended: when only the
marked post ends, the message is not changed, because the public post may still be live, and the engine logs
a note naming the post that owns it. Ending the public post updates the message.

**One price per window.** The price of the twin is recorded once, and does not count as history when the
public Offer is judged. When the marked one is a Possible Price Bug, both rows are kept, and the price
still counts once, because a price bug never enters a baseline.

**Cost.** The marked posts are searched at most once each time an Offer is judged, and only when the
deduplicator or the price history says there may be one. No index covers the search, so it reads the
table and skips older posts by the time of the post. A marked post whose post time is older than the
window is not found, and the owner gets a second message. On an invented table of 100,000 posts the search
took a median of 7 ms, against 50 ms without the time filter; an index would need a migration.

**Perks.** What the owner got is remembered for each personal Destination after the delivery, so a marked
Perk that failed does not silence the good one.

**Product name.** The deal assistant (ADR 0022) hands product names to a model, so a doubtful title is
never written as one: a known product keeps its name, and a new one is named by its Product Key until a
good title arrives.

**A post sent again with another mark.** When a post was stored but never admitted, the stricter mark
wins: it never becomes public.

## Consequences

- An older version of the engine ignores the key and would treat a stored marked Offer as public. Do not
  roll back over a database that holds marked Offers whose posts can still get comments or be sent again.
- A public Offer that arrives while the marked one is still being delivered can give the owner a second
  message: the first is not recorded yet.
- The deal assistant can still read the price and the link of a marked Offer, without its title. When the
  Product Key itself comes from the title, that key holds the title's words.
- The engine cannot tell a personal Destination that writes a public file. A Destination that feeds other
  people, such as the Offer Outbox, must be `third_party`.
