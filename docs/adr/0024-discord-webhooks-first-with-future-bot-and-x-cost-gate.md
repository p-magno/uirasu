# 0024. Discord Webhooks First over the Egress HTTP Gateway, with Gated Evolution to Discord Bot and X API v2

- **Date:** 2026-12-10
- **Status:** Accepted
- **Decides:** #7

## Context

ADR 0010 schedules `v0.4.0` international expansion across Portugal (`EUR`, `pt-PT`), Europe (`EUR`/`GBP`), and the United States (`USD`, `en-US`), where deal communities rely heavily on Discord and social feeds alongside Telegram. ADR 0008 defines the `Publisher` port around **Two-Phase Publication** (`publish` immediately delivering deterministic essentials and returning a `publication_id`, followed by optional asynchronous `edit(publication_id, update)`), allowing a documented graceful no-op `edit` only on platforms that disallow message editing.

ADR 0015 establishes an `aiohttp`-based Egress HTTP Gateway behind `HttpClient` for per-domain rate limiting, `Retry-After` handling, SSRF guards, and structured metrics. `v0.4.0` (#51) needed a non-Telegram **Publisher** strategy for US and EU **Destinations** that preserves **Two-Phase Publication**, keeps dependencies lean, and avoids premature recurring API costs.

## Decision

1. **`v0.4.0` scope — `DiscordWebhookPublisher` over the `v0.2.0` Egress HTTP Gateway** (#51). Implement `DiscordWebhookPublisher` behind the `Publisher` port using Discord's official Webhook REST API routed exclusively through `HttpClient` / `EgressHttpGateway` (ADR 0015), introducing zero extra SDK dependencies:
   - **Phase 1 (`publish`):** `POST {webhook_url}?wait=true` delivering the formatted **Offer** embed (deterministic essentials: **Canonical URL** or `third_party`-gated **Affiliate Link** per ADR 0006, **Money** price, coupon, **Niche**, **Seller Reliability**, and risk or resale alert) and returning Discord's `message_id` as `publication_id`.
   - **Phase 2 (`edit`):** `PATCH {webhook_url}/messages/{message_id}` updating the published embed in place once optional asynchronous enrichment completes (ADR 0008).
   - **Rate-limit compliance and secret isolation:** Honor Discord's `X-RateLimit-*` headers and HTTP `429` / `Retry-After` responses via the Egress HTTP Gateway; store all webhook URLs and tokens exclusively in the private deployment configuration (ADR 0001).
2. **Explicit post-`v0.4.0` evolution phases (out of `v0.4.0` scope):**
   - **Next phase 1 — Full Discord Bot (`discord.py`):** Deferred until there is real community demand for interactive slash commands, user replies, or on-demand link rewriting that push-only webhooks cannot serve; implemented later as a separate adapter behind `Publisher` without disturbing webhook delivery.
   - **Next phase 2 — X (Twitter) API v2 (`Publisher` adapter):** Deferred behind a mandatory **formal X API cost and rate-limit analysis** before any implementation begins. The analysis must evaluate current paid-tier pricing, per-post cost, monthly post quotas, and the operational impact of degrading `Publisher.edit` to a documented graceful no-op on tiers that do not allow editing published posts (ADR 0008).

**User rationale:** The owner chose Discord Webhooks over the existing `v0.2.0` Egress HTTP Gateway for `v0.4.0`, with future evolution to a Discord Bot (`discord.py`) and X (Twitter) API v2 gated on a formal X cost analysis. Reasons over the other options: Discord Webhooks add zero external SDK dependencies, natively support **Two-Phase Publication** (`POST ?wait=true` + `PATCH /messages/{id}`), cost nothing to run, fit US/EU deal communities directly, and reuse the Egress Gateway's rate-limit and offline mock-server test infrastructure. Building a full `discord.py` bot immediately would pull a heavy stateful dependency and always-on WebSocket lifecycle before any interactive community features are needed; adding X API v2 right away would expose the project to strict free-tier post limits, no-op `edit` degradation, and steep paid-tier pricing without first validating that expected reach justifies the recurring cost; Bluesky and Mastodon provide free APIs but reach a much smaller deal-hunting audience in US/EU markets than Discord or X.

## Considered Options

- **Full Discord Bot (`discord.py`) in `v0.4.0`:** Enables interactive slash commands and community replies, but introduces a heavy stateful dependency and always-on WebSocket lifecycle before interactive demand exists (retained as a future evolution phase).
- **X (Twitter) API v2 (`tweepy` or REST) in `v0.4.0`:** High reach in US hardware and gaming deal culture, but enforces strict free-tier post limits, disables message editing on the free tier (`Publisher.edit` becomes a no-op), and carries high paid-tier costs (deferred pending a formal cost and quota analysis).
- **Bluesky (AT Protocol) or Mastodon REST API:** Free official REST APIs with straightforward authentication and generous rate limits, but a significantly smaller deal-hunting audience in US/EU markets compared to Discord and X.

## Consequences

- `v0.4.0` delivers non-Telegram **Publisher** support (`DiscordWebhookPublisher`) with zero new runtime dependencies and full Phase 1 `publish` + Phase 2 `edit` parity with Telegram (ADR 0008).
- Contract and integration tests (`tests/integration/test_non_telegram_publishers.py`, #51) run 100% offline against `aiohttp`'s local test server (ADR 0015), covering `POST ?wait=true`, `PATCH /messages/{id}`, and `429` / `X-RateLimit-*` rate-limit handling with zero live credentials.
- Webhooks are push-only; interactive Discord commands remain out of scope until real community demand justifies a dedicated `discord.py` bot phase.
- No X API v2 adapter, dependency, or credential config enters the codebase until a formal cost-and-limits review approves the budget and explicitly signs off on `Publisher.edit` no-op semantics.
