# 0052. Telegram Only for Now; WhatsApp Deferred

- **Date:** 2026-12-12
- **Status:** Accepted
- **Amends:** ADR 0042 (item 1, WhatsApp delivery)

## Context

ADR 0042 left WhatsApp delivery inside `v0.4.0` once decided. On the official WhatsApp Business Platform, groups are capped at eight participants (as developers report on Meta's forum), Channels and Communities have no posting API, and individual marketing messages cost about R$ 0.32 each. Tools that post automatically to large groups, such as Manda Boa, use an unofficial linked-device connection whose ban risk falls on the number's owner.

## Decision

1. Public deal delivery stays on Telegram for now (official Bot API, free).
2. No WhatsApp Publisher is built in `v0.4.0`. The decision is revisited when the Telegram channels have an audience worth bringing to WhatsApp, or when an official way to post to Channels or large groups appears.

**User rationale:** The owner wants volume on WhatsApp, more than the five to ten manual posts a day a WhatsApp Channel would allow, and the only automatic path today is an unofficial connection on a separate SIM, as Manda Boa does, which risks bans and goes against WhatsApp's terms. Paid official messages cost too much per subscriber. He prefers to grow on Telegram first and decide WhatsApp later.

## Considered Options

- **WhatsApp Channel posted by hand (five to ten a day):** no ban risk, but low volume and daily manual work.
- **WhatsApp Community on a separate SIM, by hand:** members talk and give signals, but also manual and needs moderation.
- **Unofficial connection on a dedicated SIM:** automatic and free, but against WhatsApp's terms; the number can be banned at any time.
- **Several numbers in rotation:** keeps posting after bans, but is ban evasion against WhatsApp's terms.
- **Official API, one message per subscriber:** within the rules, but about R$ 0.32 per message.

## Consequences

- The Offer Score (ADR 0048) picks Offers for Buffer and tangara only, until WhatsApp returns.
- `v0.4.0` has one Publisher fewer.
