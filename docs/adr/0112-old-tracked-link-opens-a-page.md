# 0112. An Old Tracked Link Opens a Page with the Product and Current Options

- **Date:** 2026-12-22
- **Status:** Accepted
- **Amended by:** ADR 0117 (an Offer with any warning is not an option)
- **Decides:** part of #141
- **Relates to:** ADR 0045, ADR 0064, ADR 0090, ADR 0097, ADR 0100, ADR 0110

## Context

A post stays in the channel for good, and its Tracked Link keeps redirecting to the store. Weeks later
the price of the post is often no longer the price of the store, and the visitor finds out only there.
The Worker already holds the pushed Offers (ADR 0110) and can show something more useful.

## Decision

1. After a period, a Tracked Link opens a page with the original product and similar current options,
   saying that the price may have changed. It **never redirects straight to another product**.
2. The period is configuration.
3. It applies only to stores whose rules allow a Tracked Link (ADR 0045, ADR 0090).
4. The complete look waits for the owner's references (#141). Until then the page is simple and follows
   the design system.

5. The page says, in one discreet line in its footer, that its links are affiliate links. The line is always
   there, with or without options.

Still suspended by the owner (ADR 0110): any signal or notice that an Offer ended. The page says that the
price may have changed, and never that the offer ended, sold out or expired.

**User rationale:** The owner chose this option on 2026-12-22; no reason was recorded, for the
page or for the affiliate notice.

## Considered Options

- **Keep redirecting to the original product for good:** nothing to build, but an old post keeps
  promising a price that may be gone.
- **Redirect straight to a similar current product:** one step less for the visitor, who would land on
  something they did not choose.
- **A page with the original product and current options (chosen):** the visitor sees what changed and
  chooses; it costs one more step before the store.

For the affiliate notice (item 5):

- **A fixed line on the page (chosen):** every visitor can read it, at the cost of one more line.
- **No notice on the page:** cleaner, but only the channel's description would say it (ADR 0097).
- **A notice only for the stores whose rules ask for one:** no line where none is asked for, but each
  store's rule has to be read and kept up to date.

## Details settled during implementation

These were not put to the owner as choices, and all are cheap to change:

- **The period starts at 7 days.** The assistant proposed the number. It is
  `TRACKED_LINK_PERIOD_DAYS` in `worker/wrangler.jsonc`, whole days from 1 to 365; a missing or invalid
  value counts as 7, with a log line, and never breaks the link.
- **Age** counts from the first time the Worker stored the link. An edit of the Offer does not restart
  it. An edit that brings a new code creates a new link, with its own age.
- **The button** goes to the same address with `?go=1`, which records the click and redirects through the
  allowlist of ADR 0090, whatever the age. Opening the page records nothing. A link that the allowlist
  refuses still answers 404, without a page.
- **The options** are at most six Promotions of the same niche, pushed for the same Destination as the
  old link and first seen inside the period, whose own Tracked Link passes the allowlist. The same
  Destination keeps a click from carrying another one's Attribution Tag. A Possible Price Bug is left
  out, because the list has no room for its warning. Titles that share more significant words come
  first, then the newest. The page chooses among
  the 200 newest that meet these conditions, enabled stores included. An option may share only
  the niche, so the heading says "Outras opções atuais" and does not claim that they are similar.
- **The same product** is the same clean address (`preview_url`, else `link`) or the same words in the
  title.
- **The date** beside the price is the day the Offer was published, plus the day of its last edit when
  that is another day, because the price shown is the one of the last edit.
- **A link whose Offer is not stored** gets the page with the store, the date of the link, the notice and
  the button, without options. A database failure answers 503, as before.
- **No script, image or external request.** The page sends no referrer, so neither the store nor the
  click record learns an address from it.

## Consequences

- Nothing changes until a store enters the allowlist: today it is empty, so every Tracked Link still
  answers 404.
- The price on the page is the published one. A store whose rules demand a current price beside each
  product (Amazon, ADR 0064) cannot enter the allowlist without revisiting this page.
- The advertising notice of the channels stays where ADR 0097 put it, in their descriptions. The page has
  its own line because it is outside the channels: a visitor may never have seen a description.
- When the original product is a Possible Price Bug, its warnings, such as a possible cancellation, are
  not on the page.
- After the page, the referrer host of a click is unknown.
