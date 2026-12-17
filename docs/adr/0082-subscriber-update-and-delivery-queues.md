# 0082. Subscriber updates and delivery queues

- **Date:** 2026-12-17
- **Status:** Accepted
- **Decides:** #209, #210

## Context and decision

Commands and button taps invoke the same watch operations (ADR 0080). Start
with Telegram long polling on the engine host. It needs no public endpoint.
Use one update reader per token. If utilities share the token, route their
required update types through that reader. Track confirmed progress and use
the update ID to prevent duplicate effects on replay.

When intake must survive engine downtime, migrate to an HTTPS webhook.
Adapt polling utilities before switching and run only one intake mode at a time.
Verify origin, retain requests through outages and handle retries through the
same operations. Show pending status until the engine applies the change.

## Alternatives and consequences

An immediate webhook adds public infrastructure and still needs durable intake
to survive downtime. Polling pauses with the host and long outages risk lost updates.

A single outbound queue lets a popular watch delay editorial publication.
Separate processes would require coordinating retries and limits across workers.
Use separate editorial and subscriber queues with a shared global limit and
per-recipient controls. Reserve editorial capacity and interleave deliveries
so both queues progress. A blocked recipient should only delay its own sends.
