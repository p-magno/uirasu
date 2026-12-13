# 0053. Perks Also Go to Related Niche Channels

- **Date:** 2026-12-12
- **Status:** Accepted
- **Amends:** ADR 0051

## Context

ADR 0051 sends every **Perk** to the general channel and left open whether niche channels also receive Perks.

## Decision

1. A Perk related to a **Niche** also goes to that Niche's channel (for example, a hardware perk to the hardware channel, a free game to the games channel).
2. A Perk with no related Niche goes only to the general channel.
3. Whether a Perk relates to a Niche is decided by the same Niche rules that classify Offers (ADR 0008).

**User rationale:** The owner wants niche channels to receive the Perks that relate to them, such as hardware perks in the hardware channel, while Perks with no relation stay only in the general channel, so each niche audience gets what concerns it without unrelated noise.

## Considered Options

- **Perks only in the general channel:** simplest, but a niche audience misses perks made for it.
- **Every Perk in every channel:** maximum reach, but unrelated noise in each niche channel.

## Consequences

- Niche rules (TOML) need keywords that recognize perks, not only products.
