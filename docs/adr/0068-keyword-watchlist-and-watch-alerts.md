# 0068. Keyword Watchlist and Dedicated Watch Alerts

- **Date:** 2026-12-15
- **Status:** Accepted
- **Amends:** ADR 0025, ADR 0038
- **Decides:** #188

## Context

Uirasu already supports curated resale items (`CuratedItem`, ADR 0004) and Great Deal target prices (`TargetPrice`, ADR 0030), but both match Offers strictly by exact `ProductKey` (a known retailer native ID or exact normalized title signature). When a user or a family member asks to watch for a product across multiple stores and variants (for example, "Nike Air Force 1" across sizes, colors, and retailers without knowing each store's product ID ahead of time), exact `ProductKey` matching cannot cover it, and overloading `CuratedItem` (which models resale margin, shipping, and marketplace fees) would mix unrelated domain rules.

## Decision

1. **Dedicated pure-domain `WatchRule` and `WatchMatch` (`src/uirasu/domain/watch.py`):**
   - A `WatchRule` defines `id`, `name`, `market`, `required_words` (non-empty), optional `excluded_words`, `destinations` (non-empty, unique), optional `max_price` (positive `Money` in the market's currency), optional `niches`, and optional `retailers`.
   - Matching is accent- and case-folded **whole-word / contiguous-phrase** matching over the Offer title (every required phrase must match; any excluded phrase rejects the Offer), preventing substring false positives (such as `"Corsair Force"` matching `"air force"`).
2. **Optional `watches.toml` configuration file (amends ADR 0025):**
   - Watch Rules live in their own file `watches.toml` inside the configuration directory, preserving one file per subject and keeping personal/recipient requests out of `routing.toml` and `curated.toml`.
   - Unlike the six core files in `CONFIG_FILES`, `watches.toml` is **optional** for backward compatibility: if absent, the engine starts with no watch rules; if present (including as a symlink), it goes through the same strict containment and fail-fast validation as the other files, checking cross-file references to `routing.toml` destinations and `niches.toml` niches at load time.
3. **Dedicated `AlertKind.WATCH_MATCH`, formatter phrases, and SQLite migration `0003` (amends ADR 0038):**
   - `AlertKind` gains `WATCH_MATCH = "watch_match"`.
   - `PublishedAlert` gains optional `watch_rule_id`, persisted in `publication_alerts.watch_rule_id` via forward-only migration `0003_watch_alert.sql` so Phase 2 edits survive restarts.
   - `Formatter` renders watch alerts from the locale catalog (`watch_match` and `watch_match_max_price` in `pt-BR`: `"Alerta: {rule}"` / `"Alerta: {rule} (até {max_price})"`).
   - `Engine` routes `WatchMatch` alerts to each rule's configured Destinations while still enforcing the per-Source republication policy (`third_party_sources`, ADR 0006), the self-referral guard (`publishable_link`, ADR 0006), and per-destination deduplication (`served`). Explicit watch destinations are not blocked by `single_channel_stores` (ADR 0063), because a targeted watch alert is not a duplicate broadcast channel for the same audience.

**User rationale:** Keep personal keyword watch requests in a clean, bounded domain model with their own optional config file (`watches.toml`) so existing setups stay compatible, give recipients a clear watch-specific alert message backed by persistent state across restarts, and keep the flexibility to treat recipient DMs as `third_party` destinations when affiliate links are enabled.

## Considered Options

- **Require `watches.toml` in `CONFIG_FILES` (breaking existing configs):** stricter against misspelled filenames, but forces every existing config directory and fixture to add an empty file.
- **Embed `[[watches]]` inside `routing.toml`:** avoids a new file, but mixes public channel routing with individual keyword requests in an already large file.
- **Reuse `AlertKind.PROMOTION` without a SQLite migration:** smaller diff, but recipients cannot see which watch request triggered the DM and the database cannot distinguish watch alerts from channel promotions.
- **Overload `CuratedItem` with zero fees/shipping:** mixes resale margin logic with buyer watch requests.

## Consequences

- Existing config directories without `watches.toml` continue to load unchanged; `config/examples/watches.toml` documents the schema with synthetic examples.
- Existing SQLite databases upgrade cleanly from `user_version = 2` to `3` with a nullable `watch_rule_id` column.
- Operators must configure `watches.toml` with the exact filename; any syntax, schema, or cross-reference error fails fast at startup.
