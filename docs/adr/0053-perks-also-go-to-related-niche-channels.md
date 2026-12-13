# 0053. Perks Also Go to Related Niche Channels

- **Date:** 2026-12-12
- **Status:** Accepted
- **Amends:** ADR 0051

## Context

ADR 0051 sends every **Perk** to the general channel and left open whether niche channels also receive Perks.

## Decision

1. A Perk related to a **Niche** also goes to that Niche's channel (for example, a hardware perk to the hardware channel).
2. A Perk with no related Niche goes only to the general channel.

**User rationale:** The owner wants niche channels to receive the Perks that relate to them, such as hardware perks in the hardware channel; Perks with no relation are not sent there and stay only in the general channel.

## Considered Options

- **Perks only in the general channel:** the state ADR 0051 left open.

## Consequences

- A Perk goes through the same Niche classification every item already goes through (ADR 0008); issue #139 covers it.
