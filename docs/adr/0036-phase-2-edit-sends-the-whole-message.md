# 0036. A Phase 2 Edit Sends the Whole Message

- **Date:** 2026-12-12
- **Status:** Accepted
- **Decides:** #25

## Context

Two-Phase Publication (ADR 0008) publishes an alert at once and edits it later (an LLM summary, an out-of-stock signal). The Formatter returns named message parts (ADR 0031). The question was what a Publisher receives to edit a published message.

## Decision

`Publisher.edit(publication_id, message)` receives the **whole new message**: the Formatter renders every part again, the changes included, and the Publisher redraws the message as a whole.

**User rationale:** The owner chose the whole new message (n1) over only the changed parts (n2) so each Publisher only knows how to draw a message, never how to merge one, and editing twice with the same message gives the same result.

## Considered Options

- **Only the changed parts:** less data per edit, but each Publisher would have to remember and merge what the message already showed.

## Consequences

- The engine keeps what it needs to render the message again (the Offer and its parts) in the Offer Repository.
- `publish` and `edit` take the same message type.
