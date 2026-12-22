# 0003. Permitted Sources Only and Legitimate Egress HTTP Gateway

- **Date:** 2026-12-09
- **Status:** Accepted
- **Amended by:** ADR 0043, ADR 0062, ADR 0103

## Context

Empirical analysis of the deal-channel ecosystem (collected in November–December 2026) showed that fast deal channels do not rely on evading store anti-bot blocks with residential proxies; instead, they combine human operators, official store channels, affiliate partner feeds/coupons, and community tips. Meanwhile, major retailers actively block unauthorized HTML scraping (HTTP 403, CAPTCHAs, headless-browser blocks), and affiliate program terms prohibit unauthorized scraping and circumvention.

At the same time, the user wants to learn networking and proxies deeply and showcase proxy/HTTP engineering as a dedicated, modular strength of the project.

## Decision

1. **Permitted sources only:** Uirasu ingests offers strictly from permitted sources: official affiliate/retail APIs (e.g., Shopee Affiliate Open API, Awin Offers API, Amazon Creators API once eligible), official store Telegram channels, public feeds, and monitored Telegram channels plugged in via the private repository.
2. **Explicit prohibition on block evasion:** Scraping blocked retail storefronts or rotating proxies to bypass HTTP 403, anti-bot defenses, rate limits, or CAPTCHAs is explicitly out of scope and prohibited.
3. **Separate legitimate Egress HTTP Gateway / Proxy module (scheduled for `v0.2.0`):** Outbound HTTP requests (official API calls, public feeds, and resolving link shorteners to extract **Canonical URLs**) route through a dedicated, configurable egress proxy/gateway module behind an HTTP client port. That module enforces per-domain rate limiting, respects `robots.txt` (RFC 9309) and `Retry-After` headers, performs HTTP caching (`ETag` / `If-None-Match`), guards redirect resolution against SSRF (blocking private/loopback/link-local targets and bounding redirect hops), and emits structured latency/error metrics.
4. **Local inspection proxy in development:** Use a local inspection proxy (`mitmproxy`) during development to inspect HTTP/TLS headers, redirect chains, and real API responses.

**User rationale:** Treat proxy and HTTP gateway engineering as a real, modular architectural highlight for learning and portfolio value without violating retailer terms of service or risking affiliate account bans.

## Considered Options

- **Simple HTTP client with optional `HTTPS_PROXY` only:** Rejected because it misses the opportunity to build and demonstrate real proxy/gateway engineering (rate limiting, caching, SSRF-safe redirect resolution, observability).
- **No proxy support in the project:** Rejected because learning proxies within the project's actual networking problem is an explicit goal.
- **Direct storefront scraping with rotating residential proxies:** Rejected because it violates retailer terms of service and affiliate program rules, creates fragile maintenance and ongoing costs, and undermines the project's standing as a public engineering portfolio.

## Consequences

- Storefronts without an official API or public feed continue to be covered via official store channels and monitored Telegram channels until official APIs are available.
- The egress gateway module is isolated behind a port, allowing deterministic unit/integration tests without live internet access.
