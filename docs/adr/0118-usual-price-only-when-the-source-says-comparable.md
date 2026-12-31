# 0118. Compare with the Usual Price Only When the Source Says the Price Can Be Compared

- **Date:** 2026-12-30
- **Status:** Accepted
- **Relates to:** ADR 0004, ADR 0005, ADR 0007, ADR 0025, ADR 0034, ADR 0069, ADR 0111, ADR 0117

## Context

ADR 0117 warns about a price that looks like a mistake. Its 90% threshold needs a reference price, and
the only one the engine uses is the expected resale price of a **Curated Item**. The engine also keeps
the earlier prices of every product (ADR 0034), so a product that usually costs R$ 3,000 and appears at
R$ 30 could get the warning too.

The difficulty is trusting today's number. The engine receives a title, a price and a link; only the
**Source** sees the text of the post. In two months of saved posts, until 2026-12-29, a book was read at
R$ 2.00 from "only R$ 2 above the best price", when it cost R$ 35.78. Sixteen Offers with a valid name
had a price read wrongly, and in ten of them the text also held a value at least ten times higher. Each
of those would become a false warning on the day its product had enough earlier prices.

## Decision

1. **A new optional field, `price_comparable`, in `RawOffer` and `Offer`, `False` by default.** The
   Source sets it. `True` means: the name is valid, the post is not a list with no chosen item, it does
   not offer several capacities, and the price that was read is clear in the text. How a Source checks
   that is its own matter. The field is stored with the Offer, as `personal_only` is (ADR 0111): there
   is no migration, and a record written before it reads as `False`. It is in no message, storefront
   push or log.
2. **An optional section, `[price_bug.history]`,** with `min_samples`, `lookback_days` and `max_spread`
   (a string, ADR 0025), all required. Without the section the rule does not exist. With it, the engine
   needs a price history, as `[great_deals.price_drop]` does.
3. **The rule.** An Offer gets the **Price Mark** of ADR 0117 when all of these hold:
   - its `price_comparable` is `True`;
   - its **Product Key** is a retailer's own identifier (`native:`), which names one product of one
     store. A key made from a title never is compared;
   - its **Usual Price** exists: the median of the prices of the same key, in the same currency, never
     a Possible Price Bug or a marked one, strictly earlier than the Offer and at most `lookback_days`
     old, with at least `min_samples` of them and the highest at most `max_spread` times the lowest;
   - its price is at least `extreme_discount_percent` below that median, the same threshold as in
     ADR 0117.
4. **One warning.** An Offer under the store ceiling and 90% below its Usual Price has two reasons and
   one line.
5. **A read only when it can matter, and never in the way of the post.** What needs no history is
   decided first: a Possible Price Bug already carries the warning, so it is never compared. Without the
   section, or for an Offer that is not compared, the engine reads the history exactly when, and as far
   back as, it did before. For a compared Offer one read, as long as the longest window that applies,
   also serves the resale radar and the price drop of ADR 0069, each with its own part. **When that read
   fails, the Offer goes out without the comparison,** and the log gets a line with the type of the
   error and nothing of the post. The radar and the price drop then read for themselves, and a failure
   of theirs stops the post as it always did.
6. **The first message of a post decides, and the rest of the post follows it.** A read may fail once
   and work the next time, so the price is not compared again after a message is out. The messages in
   the next channels, a new try of the post and every edit say what the first message said: with the
   warning if it had it, without it if it did not. While no message is out, the post can still be
   compared.
   - **Nothing new is stored for this.** A marked price is already recorded as left out of the baseline
     (ADR 0005), under its product, Source, time and price. That record is the memory of the mark, and
     the price history gains two operations, `exclude` and `is_excluded`, with no table, column or
     migration. The store ceiling needs no memory: it reads only the Offer and the configuration.
   - **The baseline follows the message.** When a price that an earlier try recorded as a clean sample
     is marked before the first message, it leaves the baseline.
   - **A mark that only the usual price gave and that cannot be stored is not given.** The post goes
     out without the warning, and the log says so. Otherwise the next edit would take the warning away.
   - **When the mark cannot be read, an edit fails and its message stays as it is.** A comment or a new
     try of the post goes on and compares the price again, because the warning never holds a post.
7. **The clean price of a twin leaves the baseline with the mark.** A post that reached only the owner
   (ADR 0111) records the price of the deal, and the public post that follows records none. When the
   public post is marked, the price of the twin is flagged too, and the marked post records its own.
   Without a Price Mark nothing changes: one deal still counts as one price.
   - **The marked post records its price first, and the twin's is flagged after it.** If the first
     write fails, nothing has changed and the twin is still found. If the second fails, the warning is
     given, and the next comment or new try of the post flags the twin.
   - **Only the price of the twin itself is flagged:** same product, Source, time and price. A Source
     may send two prices of one product in the same second.
   - **A write that only the mark needs never stops the Source.** The twin is looked for among the
     clean prices, so once its price is flagged, a new try of the public post writes a price that it
     would not write without the mark. If that write fails and the Offer has a personal-only twin, the
     post goes on and the log says so. A price that the post itself had to record still stops it, as
     for any other Offer, and so does every failure without the triggers.

**User rationale:** On 2026-12-30 the owner chose option A below among the six, with no further reason.
That a failed read never stops the post follows the owner's decision in ADR 0117: a warning never holds,
delays or drops an Offer. Decisions 6 and 7 came from the reviews of the change.

## Considered Options

Measured on the saved posts, with 3 earlier prices, 60 days and a spread of 1.5: 35,753 Offers with a
known link. "Comparisons" are Offers that had a Usual Price to compare with.

- **A. The mark of the Source, with a clear price (chosen):** 3 warnings and none known to be wrong,
  with 9,172 comparisons. No migration, and going back is removing the section. The engine does not
  know whether an earlier price came from a doubtful post; no warning changed because of that.
- **B. The same mark, without checking that the price is clear:** 4 warnings, one of them wrong (the book
  at R$ 2.00), with 9,182 comparisons.
- **C. A column in the price history, with a migration:** only prices marked as good would make the Usual
  Price. The same warnings as A, or as B without the clear price. It starts slowly, because the old
  prices have no mark (707 comparisons in the first 8 days against 1,740), and an older version refuses
  the migrated database, so going back means restoring a copy.
- **D. The engine decides from the title:** nothing new between Source and engine. 4 warnings, with
  10,259 comparisons, and it is exposed to 26 wrong readings in the period, against 10 in B and none of
  them in A.
- **E. The Source does the arithmetic and sends the warning:** through the text field the signals already
  read. No change in the engine, but the Source needs its own price history, and a field is used for
  what it was not made for. Not measured.
- **F. Do not compare with the history:** the ceiling and the word signals stay. One doubtful warning is
  lost in the period.

## Consequences

- Of the three warnings, two were already found by the store ceiling. The third, a phone at R$ 30.00
  against a median of R$ 2,955.50, is probably a mistake of the channel and not of the store. The rule
  adds a line to two messages. The general channel had 259 messages before and after, since a price
  that far below its median already reached it as a price drop.
- A Source that never sets the field changes nothing.
- **After a failed read, the price enters the baseline like any other,** unless the store ceiling marked
  it: nothing said that it looked like a mistake. A post whose first message went out like that never
  gets the warning later, even when the history works again.
- **The read is synchronous, so a slow one delays the post by the time it takes.** There is no time
  limit of its own. Measured on the file of the two-month replay, with 37,794 prices: 0.01 ms in the
  typical case and 2 ms at worst, in 127,824 reads. In another run, with the computer very busy, the
  typical case was 0.02 ms and the worst 125 ms, in 63,912 reads. When another process keeps the file
  locked, SQLite waits for 5 seconds before the read fails, and only then does the post go out without
  the comparison. The reads the engine already did have the same limit.
- **Two failures can still split a post.** When a comment or a new try cannot read the mark, and the
  history fails too, or failed the first time, the message that goes out then may differ from the ones
  before it, and a later edit may add the warning to them. No message loses a warning it had.
- If the clean price of a twin cannot be flagged, the warning goes out and that one price stays in the
  baseline until the next comment or new try of the post, or until it leaves the window. The log says so.
- **After hours, a twin whose price was flagged is no longer found.** The deduplicator forgets it when its
  window ends, and the clean prices no longer show it. If a marked post stopped before its messages and
  is sent again only then, the owner may get a second message about the same deal. The channels do not.
- A comparable Offer costs one read more than before only when neither the radar nor the price drop
  reads the history.
- An earlier price that was read wrongly only silences the rule: the spread passes the limit and there is
  no Usual Price, until that price is older than `lookback_days`.
- The check of a clear price only sees a mistake when the right value is also in the text.
- The spread, the samples and the window were chosen on one period that includes a Black Friday. They
  are configuration, to be reviewed with new data.
