# 0084. Watch access, VIP scope and checkout

- **Date:** 2026-12-17
- **Status:** Accepted
- **Decides:** #204, #205, #212

## Context and decision

The free pilot (ADR 0078) should let subscribers try several interests while
keeping delivery volume measurable. Allow three product families per free
subscriber. Accepted variants share their family's slot. Deliver customized
messages only to the subscriber who owns the watch (ADR 0077).

Plan a higher VIP quota, full history and advanced price-drop filters. Set the
quota after measuring usage and cost per subscriber. Keep resale separate.
Defer billing and payment selection until retention is understood. Keep the
pilot free. Alerts may open a store or cart. The shopper places and pays for
the order. Never purchase automatically.

## Alternatives and consequences

One family limits exploration. Five or unlimited families increase queue load.
Unlimited VIP access makes capacity difficult to predict and bundles require
additional accounting. History and filters test demand beyond volume alone.
Choosing Stars or independent web billing now would introduce refund and
subscription obligations early.

Delivery to contacts or groups requires consent, opt-out and abuse controls.
Information alone adds shopping steps, while ordering on someone else's behalf
would require account access and financial authorization.
