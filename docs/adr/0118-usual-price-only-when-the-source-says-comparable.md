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
5. **One read.** The resale radar, the price drop of ADR 0069 and this rule share one read of the
   history per decision, as long as the longest window that applies; each one uses its own part. A
   repeated post and a personal-only twin count as they already did.

**User rationale:** On 2026-12-30 the owner chose option A below among the six, with no further reason.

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
- **A read that fails stops the post, as every other read of the engine already does.** The error leaves
  `Engine.handle`, the runner logs it and ends the pass. The post was admitted before the read, so when
  the Source sends it again its missing publications go out, with the warning. The rule adds no read of
  its own when the radar or the price drop already reads the history.
- An earlier price that was read wrongly only silences the rule: the spread passes the limit and there is
  no Usual Price, until that price is older than `lookback_days`.
- The check of a clear price only sees a mistake when the right value is also in the text.
- The spread, the samples and the window were chosen on one period that includes a Black Friday. They
  are configuration, to be reviewed with new data.
