# 0031. The Formatter Returns Named Message Parts

- **Date:** 2026-12-12
- **Status:** Accepted
- **Decides:** #25, #26

## Context

The **Formatter** decides what an alert says (ADR 0008); a **Publisher** posts it to Discord, Telegram, or the terminal (ADR 0024). The contract between them is what the Formatter hands over: one ready text, named parts, or a separate formatter per channel.

## Decision

The Formatter returns a structured message of **named parts**: title, price line, coupon, niche, seller reliability note, warnings (such as the physical-receipt warning), and link, plus the Phase 2 update parts (ADR 0008). Each Publisher renders these parts its own way: a colored card on Discord, plain lines on the terminal. Publishers never decide what to say, only how to show it. User-facing text leaves the domain: the price bug warning moves from `classification.py` to the Formatter (#26).

**User rationale:** The owner chose named parts (i2) over ready text (i1) and one formatter per channel (i3) so what an alert says, including the mandatory warnings, is decided and tested in one place, while each channel shows it in its own way; changing how a channel looks never changes what is said.

## Considered Options

- **Ready text with light Markdown:** simplest to test, but Discord would not use its cards and each Publisher would have to fix the text for its own Markdown rules.
- **One formatter per channel:** full control of each channel, but the decision of what to show would repeat, and one channel could miss a mandatory warning.

## Consequences

- The `Publisher` port (#25) receives the structured message in `publish` and its update in `edit`.
- Each Publisher adapter carries its own rendering code and tests.
- Contract tests can check that every Publisher shows every part, including warnings.
