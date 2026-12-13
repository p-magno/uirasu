# 0054. Offer Outbox: Versioned JSON Lines for the Sister Video Project

- **Date:** 2026-12-12
- **Status:** Accepted

## Context

The owner's private video project (tangara) turns Offers into short videos. In that project's ADR 0004 (2026-12-11/12) the owner decided how the two projects exchange Offers; this ADR records the uirasu side of the same decision.

## Decision

uirasu gets a generic `Publisher` that appends each Offer routed to the video project as one line of a JSON Lines file, the **Offer Outbox**, following a versioned JSON Schema. The video project only reads the Offer Outbox. Both repositories run contract tests against the same schema version; a breaking change bumps the schema's major version.

**User rationale:** The two projects never depend on each other's internals, so the video project can be built and tested with fixture files before uirasu's Shopee source exists, in any language, and its CI never needs access to the private uirasu repository. Installing uirasu as a dependency would tie it to Python and to every internal change, a webhook would turn it into an always-on server when a few videos a day need no real time, reading uirasu's database would break silently on any table change, and a message broker is one more service for very little volume.

## Considered Options

- **Import uirasu as a dependency:** coupling to internals and to Python; private-repo access in CI.
- **Webhook from uirasu:** always-on server, no need for real time.
- **Read uirasu's SQLite database:** silent breakage on schema changes.
- **Message queue:** an extra service for low volume.

## Consequences

- Issue #149 implements the publisher and publishes the schema.
- Both projects keep the Offer Outbox on the same machine or a synced folder.
