# 0015. `aiohttp` and `protego` for the Egress HTTP Gateway

- **Date:** 2026-12-09
- **Status:** Accepted
- **Decides:** #3

## Context

ADR 0003 schedules a legitimate Egress HTTP Gateway for `v0.2.0`: every outbound request (official APIs, public feeds, resolving link shorteners into a `CanonicalUrl`) goes through it, with per-domain rate limiting, `robots.txt` (RFC 9309), `Retry-After`, `ETag` caching, SSRF-safe redirect resolution and metrics. An HTTP client library and a `robots.txt` parser had to be chosen.

## Decision

1. The gateway adapter behind the `HttpClient` port uses an `aiohttp` client session.
2. Redirects are followed manually (`allow_redirects=False`), validating every hop; a custom resolver/connector blocks every non-public address before connecting (private, loopback, link-local, unspecified, multicast, shared/CGNAT and reserved ranges, including IPv4-mapped IPv6), and the number of hops is bounded.
3. `protego` parses `robots.txt` according to RFC 9309.
4. Integration tests run offline against `aiohttp`'s own local test server through a test-only resolver that the test injects explicitly; separate tests prove that the production configuration blocks loopback and every other non-public range.

**User rationale:** Chosen with the bot's future growth in mind.

## Considered Options

Options presented in the decision round of 2026-12-09 (the issue's list plus other viable options):

- **`httpx` + `protego`:** Sync and async from the same API and a built-in mock transport; it was the issue's recommendation.
- **`requests` + `protego`:** The best-known client, but synchronous only, while the Telegram sources plugged in through entry points are asyncio-based.
- **Standard library (`urllib` + `urllib.robotparser`):** No dependencies, but synchronous, awkward redirect control and incomplete RFC 9309 wildcard support.

## Consequences

- The gateway is asyncio-only, like the Telegram sources; synchronous callers enter through `asyncio.run` at the edge.
- `aiohttp` also ships an HTTP server, available later for webhooks (for example Telegram button callbacks) without another library.
- LLM SDKs adopted in `v0.3.0` may still bring `httpx` as a transitive dependency; the gateway does not use it.
