# 0079. Isolated optional WhatsApp delivery

- **Date:** 2026-12-17
- **Status:** Accepted for planning, activation deferred
- **Amends:** ADR 0052
- **Relates to:** ADR 0076

## Context and decision

The owner revisited the deferral in ADR 0052 and selected a dedicated-number, unofficial
bridge as the preferred candidate for optional subscriber delivery. Keep operational
configuration private and the adapter disabled. Validate isolation with a simulated transport.
Telegram remains the active delivery path.

## Alternatives and consequences

Telegram alone defers expansion. Manual posting limits volume. The official API requires
a separate cost assessment. A shareable website alone does not deliver an alert.
The selected option can violate platform restrictions and expose the number to suspension.
A separate number does not remove these risks. Do not connect a live number unless the
proposed use is permitted and separately authorized. Revisit the choice if incompatible.
No library, session handling approach or production deployment is approved here.
