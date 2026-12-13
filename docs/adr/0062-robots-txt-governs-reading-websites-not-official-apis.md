# 0062. robots.txt Governs Reading Websites, Not Official APIs Called With a Token

- **Date:** 2026-12-13
- **Status:** Accepted
- **Amends:** ADR 0003 (item 3, for the Telegram Bot API)
- **Decides:** part of #167

## Context

ADR 0003 sends every outbound request through the Egress HTTP Gateway, which reads the site's `robots.txt` before each request and never works around a refusal. The Telegram Publisher (#167) posts to the public channels through the official Telegram Bot API, called with the bot's token. On 2026-12-13, `https://api.telegram.org/robots.txt` answered `User-agent: *` / `Disallow: /`, so the gateway refuses every Bot API call. `robots.txt` (RFC 9309) tells crawlers which pages they may read; the Bot API is the channel Telegram itself gives a bot to post with its token, and the private forwarder already calls it directly.

## Decision

1. `robots.txt` governs reading websites (following a link to its Canonical URL, reading a feed or a page). It does not govern an official API called with the owner's own credentials.
2. The Telegram Publisher calls the Telegram Bot API directly, outside the gateway, with its own pacing (about 20 messages a minute per channel) and with the wait Telegram asks for on HTTP 429.
3. Everything that reads a website still goes through the gateway, with its `robots.txt` check, unchanged.

**User rationale:** Nothing changes in the engine, and it is the same path the private forwarder already uses and has already tested.

## Considered Options

- **A list of official API hosts where the gateway skips `robots.txt`:** one place for every network request and its metrics, and ready for the official APIs of `v0.3.0`, but it changes the public gateway and the token travels in the request path, which the gateway keeps in its errors.
- **A Telegram client library (python-telegram-bot or aiogram):** pacing and HTTP 429 already handled, but a large new dependency for two calls (send and edit a message).
- **Posting with the owner's own Telegram account (the collector's session):** no bot needed, but the personal account would post on its own and could be lost to an abuse block, and the session cannot serve two programs at once.

## Consequences

- The Publisher's pacing and send counts live in the Publisher, apart from the gateway's metrics.
- The Publisher keeps the token out of every log line and error (sabotage test in #167).
- How the official retail APIs of `v0.3.0` (#40, #41, #42) meet the gateway's `robots.txt` check is decided in those issues; this record covers the Telegram Bot API only.
