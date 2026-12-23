# 0114. A Channel Only for Doubtful Offers, with the Reason

- **Date:** 2026-12-23
- **Status:** Accepted
- **Relates to:** ADR 0006, ADR 0010, ADR 0030, ADR 0109, ADR 0111

## Context

ADR 0111 lets a Source mark an Offer with a doubtful title, so that it reaches only the owner. A Routing
Rule could not tell a marked Offer from the others: a personal Destination that matched every Niche would
receive the good Offers too, which the owner already sees in the public channels. The message did not say
what was wrong with the title either.

## Decision

The owner decided on 2026-12-23 to receive the doubtful Offers in a channel of his own with nothing else in
it, for a trial period: he looks at each one, the rules improve, and the Offers move to the normal channels.

- A Routing Rule gets `marked_only` (`false` by default). It then applies only to an Offer marked
  `personal_only`.
- `RawOffer` and `Offer` get `personal_only_reason`, an optional text of up to 200 characters. The message
  shows it as a warning. This replaces the "no extra notice" of ADR 0111 when the Source gives a reason;
  without one, the message is the same as before.

**User rationale:** "to identify and try to solve the problem in a trial period, until all of them are
included" (his words, translated).

## Considered Options

- **A channel only with the doubtful Offers (chosen):** everything to review is in one place. It needs an
  option in the rules.
- **A personal channel with today's rules:** no change in the engine, but the good Offers arrive too.
- **A daily summary:** little noise, but more code, and a short-lived Offer arrives late.
- **Not receiving them:** nothing to do, but the good Offers with a doubtful title are lost.

## Implementation Details (implementer's choice, not the owner's)

- A `marked_only` rule that names a public Destination, or routes coupons, could never deliver anything, so
  the configuration is refused with the number of the rule.
- `marked_only` changes only which Offers a rule accepts. That a marked Offer never reaches a public
  Destination is still decided in one place, `Router.republishes`.
- A personal and a public Destination with the same publisher and target are refused in every
  configuration, with or without a `marked_only` rule: a marked Offer would reach the public channel through
  the personal id. The targets are compared without outer spaces, a leading `@` and letter case.
- The reason is stored inside the Offer record. A record without the key loads without a reason, so no
  migration is needed. An older version of the engine ignores both keys; the limit in ADR 0111 about
  rolling back still applies.
- The reason is text and not a code, because each Source has its own rules. The engine never reads it.
- A post that was stored but not admitted, and comes again marked, keeps what was stored about the reason,
  as it does with the mark: an edit reads the stored record, so the message and its edit say the same.
- When a good title comes after the doubtful one, the public Offer goes to the public channels. The message
  in the trial channel stays as it was, because the public Offer does not match the `marked_only` rule.

## Consequences

- The owner still receives the marked Offers through any other personal rule that matches them, so the trial
  Destination should be named only in `marked_only` rules.
- A marked Perk reaches the trial channel without its reason, because a Perk is not stored as an Offer.
- **Limit:** the engine cannot tell that `@offers` and `-1001234567890` are the same channel, nor that two
  Publishers write to one place, nor that `state/x` and `./state/x` are one file of the Offer Outbox. The
  owner must check that the target of the trial Destination is his private channel. A target that depends on
  letter case, such as a file path, is refused if it differs from the other one only by case.
- Measured volume: about 190 doubtful Offers a day before any improvement of the rules.
