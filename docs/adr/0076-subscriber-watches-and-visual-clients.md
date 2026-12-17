# 0076. Subscriber watches and staged visual clients

- **Date:** 2026-12-17
- **Status:** Accepted
- **Decides:** #202, #203, #206
- **Relates to:** ADR 0045, ADR 0055, ADR 0068

## Context

Manual operator rules cannot provide self-service watch management. A subscriber should be able
to select a product and consider related variants while setting up an alert. The owner requested
a visual pilot followed by a standalone experience.

## Decision

Keep subscriber-owned watches in Uirasu in a dedicated SQLite store using WAL, separate from
editorial routing. Keep existing file rules compatible. Restrict every operation to its owner.
Only operators control editorial destinations.

Start with the watch application layer, then extend the Cloudflare Worker and D1 storefront with
search, thumbnails and watch setup on the web and in a Telegram Mini App. The storefront does
not become the authority for subscriber rules. Follow the pilot with a standalone client.
The choice between a dedicated web service and native application remains open.

## Alternatives and consequences

Editing shared configuration introduces concurrent edits and ownership problems. An independent
watch service adds deployment and synchronization work. Keeping matching in a private wrapper
duplicates core rules. A chat-only client lacks visual comparison. Hosting the public interface
on the operator machine adds availability and exposure concerns. An immediate standalone launch
would require a client decision before validating the pilot.

This sequence keeps the matching rules reusable. Identity and synchronization require separate decisions. ADRs 0080–0083
cover interactions, variant suggestions and delivery scheduling. No production data is published.
