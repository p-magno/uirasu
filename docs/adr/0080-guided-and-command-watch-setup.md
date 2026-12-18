# 0080. Guided buttons and commands for subscriber watches

- **Date:** 2026-12-17
- **Status:** Accepted
- **Decides:** #207
- **Relates to:** ADR 0076

## Context and decision

The owner chose both guided buttons and typed commands (D3.1 C) for watch management.
Both entry points invoke the same owner-scoped operations. Show a summary before saving,
reject stale actions and make repeated confirmations idempotent.

## Alternatives and consequences

Commands alone require remembering syntax. Buttons alone require extra navigation for
frequent actions. Supporting both requires consistent validation, confirmation and error
messages. This decision does not select long polling or a webhook for inbound updates,
outbound queues, or the cadence of offer collection.
