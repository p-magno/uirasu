# 0057. Start on workers.dev, Buy an Own Domain Later

- **Date:** 2026-12-12
- **Status:** Accepted
- **Decides:** #132

## Context

The Storefront and the Tracked Links need an address (ADR 0045). On 2026-12-12, `uirasu.com` was registered by a third party (since 2025-11-05, a registrar parking page with no product), while `uirasu.com.br`, `uirasu.net`, `uirasu.app`, `uirasu.dev`, `uirasu.io` and `uirasu.org` were free.

## Decision

1. The Worker starts on the free `workers.dev` subdomain.
2. An own domain is bought later.

**User rationale:** The owner prefers to start at no cost and buy the domain later. Buying `uirasu.com.br` now (about R$ 40 a year) would add a cost before the Storefront has any traffic.

## Considered Options

- **Buy `uirasu.com.br` now:** trust and brand from the first link, a small yearly cost from day one.
- **Stay on `workers.dev` for good:** no cost ever, less trust.

## Consequences

- Domain endings are first come, first served: the free ones stay available only until someone registers them.
- Links published on `workers.dev` point to that address; how they follow the move to the own domain is decided when the domain is bought.
