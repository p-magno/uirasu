# 0040. The RSS Plugin Reads Its Own `feeds.toml`

- **Date:** 2026-12-12
- **Status:** Accepted
- **Decides:** #49

## Context

Each feed needs an address, a Market, a poll interval, and where its price is. ADR 0037 says a Source plugin receives only its Source id and reads its own configuration, while `sources.toml` only names the plugin.

## Decision

The `rss` Source plugin reads a `feeds.toml` file whose path is in the environment variable `UIRASU_FEEDS`. Each `[[feeds]]` entry names the Source id it serves (`source`, the id in `sources.toml`), its `url`, its `market`, `poll_minutes`, `max_age_hours` (older items are not published), and optionally `price_field`. The file is validated with Pydantic at the edge (ADR 0013), like the other TOML files (ADR 0025): unknown keys and bad values stop loading with the key in the message.

**User rationale:** The owner chose a file of the plugin's own (p1): it applies his choice for ADR 0037 to RSS, so the public configuration only names the plugin, and his list of feeds can stay out of the public repository.

## Considered Options

- **Environment variables only** (`UIRASU_FEED_<ID>_URL`, …): no new file, but several variables per feed and no validation with clear messages.
- **Change ADR 0037 so plugins receive the `--config` folder:** everything in one folder, but it moves towards the option the owner rejected there and changes the contract of every plugin, private ones included.

## Consequences

- `config/examples/feeds.toml` shows the format with a synthetic feed; `sources.toml` gains a Source with `plugin = "rss"` only when a deployment sets `UIRASU_FEEDS`.
- Until the Engine runs several Markets (#47, #48), only feeds of the Engine's Market (Brazil) can be published.
