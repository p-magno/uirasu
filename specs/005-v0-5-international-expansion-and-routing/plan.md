# Implementation Plan: v0.5.0 — Multi-Region & International Expansion (PT, EU, US) and Multi-Channel Routing

**Branch**: `005-v0-5-international-expansion-and-routing` | **Date**: 2026-12-09 | **Spec**: [spec.md](./spec.md)

## Summary

Expand `uirasu` internationally across Portugal (`EUR`, `pt-PT`), Europe (`EUR`/`GBP`), and the United States (`USD`, `en-US`) by adding regional URL canonicalizers, locale-aware formatting templates, permitted regional `Source` adapters, multi-handle `(Market, Niche)` TOML routing examples, and non-Telegram `Publisher` adapters.

## Technical Context

- **Language/Version**: Python 3.11+
- **Primary Dependencies**: Reuses `v0.1.0` core + `v0.2.0` Egress HTTP Gateway (ADR 0015); `DiscordWebhookPublisher` over the Egress HTTP Gateway with zero extra SDK dependencies (ADR 0024), plus the `v0.3.0` read-only MCP server over `stdio` (`uirasu[mcp]`, ADR 0022) for the installable plugin bundle.
- **Testing**: `pytest` (regional fixture suites, `Hypothesis` multi-locale price/URL tests, `Publisher` contract tests), `mutmut`.

## Constitution Check

- [x] Zero core domain rewrites needed — `Money` and `Market` seams built in `v0.1.0` (ADR 0010)
- [x] Permitted sources only (ADR 0003)
- [x] Self-referral guard preserved across all international destinations (ADR 0006)
- [x] Non-Telegram publisher platform/SDK choice deferred to `decision:` issue `D007` (Principle VI)

## Project Structure

```text
src/uirasu/
├── markets/
│   ├── pt.py                  # Portugal retailers canonicalization & locale profile
│   ├── eu.py                  # EU/UK retailers canonicalization & locale profiles
│   └── us.py                  # US retailers canonicalization & locale profile
├── sources/
│   └── rss_feed.py            # Generic permitted public RSS/Atom feed Source adapter
├── formatting/
│   └── templates/             # Localized templates (pt-BR, pt-PT, en-US, es-ES, de-DE)
└── publishers/
    └── discord_webhook.py     # DiscordWebhookPublisher over Egress HTTP Gateway (ADR 0024)

config/examples/
└── multi_market_routing.toml  # Sample (Market, Niche, Kind) multi-handle routing config
```

## Complexity Tracking

No constitution violations.
