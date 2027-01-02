# 0120. The Personal Alert Says When the Price May Be of Another Item

- **Date:** 2027-01-02
- **Status:** Accepted
- **Relates to:** ADR 0007, ADR 0074, ADR 0111, ADR 0116, ADR 0118

## Context

Some posts are lists: several products, each with its price and its link. A **Source** reads one name
and one price from a post. When it cannot tell which item the name belongs to, the price may be the one
of another item, usually the lowest of the list. A **Subscriber Watch** compares only the name, so its
owner can get an alert with the name of one product and the price of another.

The engine cannot see this by itself: it receives a name, a price and a link, never the list.

## Decision

1. **The alert goes out as before, with one more line:** "Post com vários produtos: confira o preço
   deste". It is the first of the warnings.
2. **A new optional field, `price_item_unknown`, in `RawOffer` and `Offer`, `False` by default.** The
   Source sets it when the post is a list and the item was not recognized. When the item was
   recognized, the field stays `False` and the alert has no extra line. `offers_several_products`
   (ADR 0116) already tells a list from its text.
3. **Only the alert of a Subscriber Watch reads the field.** No public message, Storefront push, price
   history, deduplication, route or language model does, so their text and their number do not change.
4. **No alert is dropped or delayed because of the field.**

**User rationale:** The owner chose option B below and the exact wording of the line, and decided that no
alert may be lost and that the public channels stay as they are. No further reason was recorded.

## Considered Options

- **A. Leave it as it was:** nothing to change, and the reader has no sign that the price may be wrong.
- **B. Send it with a line that asks to check the price (chosen):** no alert is lost and the reader knows
  what to check. The price shown may still be wrong, and some right prices get the line too.
- **C. Send nothing when the item was not recognized:** no wrong price, and the alerts whose price was
  right are lost with the others.

## Implementation Details (implementer's choice, not the owner's)

**Stored with the post.** The Offer is already stored as JSON, and the field goes in it, as
`price_comparable` does (ADR 0118): there is no migration. An alert that failed and is sent after a
restart reads the stored Offer, so without this it would lose the line. A record written before the field
reads as `False`. An older version ignores the field, so going back needs nothing.

**The public formatter does not know it.** `Formatter.alert` never reads the field.
`SubscriberDelivery` adds the line of `Formatter.price_item_warnings` to its own message.

## Consequences

- A Source that never sets the field changes nothing.
- The line says that the price must be checked, not that it is wrong.
- A file Watch Rule (`watches.toml`) does not show the line, even to a personal Destination: its message is
  built like the ones of the channels.
- An `UncheckedPost` has no such line, because a list is never sent as one (ADR 0116).
- A post stored before its Source knew the field keeps `False`, so a late alert about it has no line.
