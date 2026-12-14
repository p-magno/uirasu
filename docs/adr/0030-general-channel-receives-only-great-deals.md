# 0030. The General Channel Receives Only Great Deals

- **Date:** 2026-12-12
- **Status:** Accepted
- **Amended by:** ADR 0051, ADR 0063
- **Decides:** #24

## Context

Routing rules map `(Market, Niche, Kind)` to **Destinations** (#24, ADR 0024). A niche rule (for example hardware to a hardware channel) and a rule for every niche (`*`, a general channel) can match the same Offer. The question was whether both apply or the specific one replaces the general one.

A study of the nine monitored Telegram source channels over 180 days (about 800 offers a day; 12/12/2026) measured which offers people actually bought, counted as comments such as "comprei" or "peguei" under the source post:

| Rule for the general channel | Offers a day | Share of offers with 3+ purchase comments it catches |
|---|---|---|
| Price 40%+ below the reference price | 16 | 5% |
| Only posts that say "bug" | 0.2 | 2% |
| Price at or below R$ 20 | 49 | 20% |
| 2+ purchase comments within 15 minutes | 2 | 74% (88% of those with 5+) |

The third purchase comment arrives a median of 9 minutes after the post. The most bought offers were absurd prices on normally expensive items (sneakers for R$ 10, a phone for R$ 1, an 18-liter paint can for R$ 6).

## Decision

1. Every rule that matches an Offer applies (additive): a niche channel receives every Offer of its niche.
2. A Routing Rule can be **great deals only**. The general channel's rule (every niche, `*`) is one: the channel receives an Offer of any niche only when the Offer is a **Great Deal**, which is any of:
   - **Target price:** the Offer is a product the owner lists with a target price (for example a PS5 at R$ 1,500 or less, an AW2725QF monitor at R$ 2,000 or less) and its price is at or below that target. It goes out immediately.
   - **Possible Price Bug** (ADR 0005). It goes out immediately.
   - **Community signal:** the source post receives at least 2 purchase comments within 15 minutes. It goes out when the signal arrives.
3. The target prices, the purchase words, and both thresholds (2 comments, 15 minutes) are configuration, not code (ADR 0025).

**User rationale:** The owner wants the general channel to carry only the very good deals of every niche, such as whey for R$ 10, a PS5 for R$ 1,500, or an AW2725QF for R$ 2,000, while each niche channel keeps every offer of its niche. He chose the community signal together with target prices because the study showed the people who bought are the best judge of a great deal (2 a day, catching 74% of the most bought offers, against 5% for a discount threshold), and target prices send the products whose good price he already knows without waiting for comments.

## Considered Options

- **Specific rule replaces the general one:** the general channel would only receive niches without their own rule, never the best deals of the other niches.
- **Every rule applies with no gate:** the general channel would repeat every niche channel.
- **Discount over the reference price:** immediate, but 16 offers a day and only 5% of the most bought ones.
- **Target prices only:** exact for the listed products; anything unlisted would never reach the general channel.
- **Community signal only:** misses the known products during the minutes the signal takes.
- **Price bugs only:** 0.2 a day; good deals that are not bugs would never reach the general channel.

## Consequences

- `RoutingRule` gains a "great deals only" flag, and routing receives whether the Offer is a Great Deal.
- A Great Deal policy in the domain decides from the target prices, the classification, and the purchase comments; the community signal needs the source to report comments on its posts.
- An Offer can reach the general channel minutes after its niche channel, when the signal arrives.
- Source channels without a comments group can only reach the general channel through target prices or price bugs.
