# 0116. A Personal Alert May Go Out Without a Checked Store Link

- **Date:** 2026-12-29
- **Status:** Accepted
- **Relates to:** ADR 0003, ADR 0007, ADR 0065, ADR 0074, ADR 0087, ADR 0111

## Context

The gateway obeys `robots.txt` (ADR 0003, ADR 0065), and that of some large stores refuses their short links.
A Source that reads a post with such a link knows the name and the price in the text, and nothing of the
store: not the product, not the current price, not the seller. Until now that post was dropped, so a
**Subscriber Watch** stayed silent exactly where many of the deals are.

## Decision

The owner decided on 2026-12-29 that a personal price alert may go out without opening the store link,
and made two choices about how:

1. **A separate entry.** The post reaches the engine as its own event, `UncheckedPost`, marked as not
   checked, and only the personal alert reads it. A post that lists several products gives no alert.
2. **A short memory.** "Already told" is kept in memory for six hours, without a table or a migration. An
   alert may repeat after a restart.

What follows from the decision:

- **Only personal alerts.** Nothing of an `UncheckedPost` is stored, deduplicated, priced, routed or
  enriched: it reaches no public Destination, no Storefront, no price history and no language model.
- **The message** carries the name, the price and the address of the public post, as text. It never
  carries the store link of the post, which belongs to another affiliate: not in the text, not as a button and
  not as a preview. It says that the product was not checked and asks the reader to check the model and
  the seller before paying.
- **`robots.txt` is still obeyed.** The link is not opened by any other route, not even to check it.
- **Its own switch.** `enable_unchecked_alerts` is off by default, off while the flags are unreachable, and
  off whenever the pilot's own switch (`enable_watch_chat`) is off.

**User rationale:** The alert was missing the stores whose short links `robots.txt` refuses. For the two
choices above the owner recorded no reason.

## Considered Options

Whether to alert at all:

- **Alert from the text of the post (chosen):** covers those stores today. Nobody checked the product, the
  price or the seller.
- **Official access to the stores:** checked data, but it depends on each store's approval and terms.
- **Open the link anyway:** checked data, against the store's `robots.txt` and ADR 0003.
- **Leave it as it was:** no risk of a wrong alert, and the deals of those stores stay unseen.

How the post reaches the engine:

- **A. A separate event (chosen):** what reads a `SourcePost` cannot publish or store it by mistake. One more
  type in the contract with each Source.
- **B. A `SourcePost` without a link:** no new type, but every step that reads one would have to remember that the
  link was not checked; one that forgets leaks it.
- **C. The engine resolves the link itself:** one place for the refusal, but the engine would need network access
  and the store rules that belong to each Source.

How "already told" is remembered:

- **In memory for six hours (chosen):** nothing to migrate and nothing stored. A restart forgets it.
- **In a database table:** survives a restart, at the price of a migration and of storing what each person was
  told.

## Implementation Details (implementer's choice, not the owner's)

**Contract.** `UncheckedPost(source, post_id, posted_at, offer, post_url)`. `offer.url` must be `None`. `post_url`
must be the address of a post in a public Telegram channel, or `None` for a private channel; any other value is
refused. The engine sees only a name and a price, so the Source calls `offers_several_products(text)` and
sends no event for a list.

**Private channel.** The post has no address other people can open, so nobody is told and the engine logs a note.

**The same deal.** Two posts are the same deal when they have the same whole price and all the identifying words of one
title are in the other. Groups write the same product in different ways, so a few repeats remain; a looser rule
silenced different products. The memory is kept for each subscriber and starts when the alert was delivered: a
failed one does not silence the next group. A known repeat never enters the sending queue, and what expired is dropped for
everybody, also for a subscriber who left. While the switch is off, nothing is remembered.

**The same product with a checked link.** The checked alert always goes out, even after an unchecked one, because it
brings the store link. An unchecked one is not sent when the checked one was delivered in the last six hours.

**Same rules as other alerts.** A doubtful title (ADR 0111) and a Perk alert no subscriber. The watch, the switches
and the address are read again right before sending.

## Consequences

- An alert can name the wrong model, when the group wrote it wrong, or point to a seller nobody evaluated. The message
  says so, and the reader decides.
- On 661 saved posts labelled with the right answer, 93 of the 96 that should alert did, all with the right price, and
  none of the others did. Two of the three missed ones are lists. With the six-hour memory those 93 become 42 messages.
- The alert is not a stored publication: it is never edited, so it does not show that the deal ended.
- When the switch is turned on, the engine does not know the checked alerts it sent before, so an unchecked alert may
  repeat one of them.
- The switch is read for each post and again before each send, so turning it off stops new alerts at once,
  without a restart.
