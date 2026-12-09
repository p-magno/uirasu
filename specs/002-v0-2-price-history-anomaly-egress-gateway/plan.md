# Implementation Plan: v0.2.0 — Price History, Continuous Product Discovery, Anomaly Detection, and Egress HTTP Gateway

**Branch**: `002-v0-2-price-history-anomaly-egress-gateway` | **Date**: 2026-12-09 | **Spec**: [spec.md](./spec.md)

## Summary

Add SQLite-backed price history and continuous `DiscoveredProduct` tracking, implement statistical historical anomaly detection (completing the hybrid resale radar with `PossiblePriceBug` baseline isolation), and build the standalone legitimate Egress HTTP Gateway behind an `HttpClient` port with rate limiting, `robots.txt`, `ETag` caching, SSRF-safe redirect resolution, and observability.

## Technical Context

- **Language/Version**: Python 3.11+ (`sqlite3`, `ipaddress`, `statistics`, `decimal.Decimal`)
- **Primary Dependencies**: HTTP client library & RFC 9309 `robots.txt` parser pending `D003`; SQLite migration strategy pending `D004`; local dev inspection via `mitmproxy` (ADR 0003).
- **Storage**: SQLite (`src/uirasu/adapters/sqlite_repository.py`).
- **Testing**: `pytest` (unit, local HTTP integration, sabotage, `Hypothesis` property tests on anomaly math & SSRF IP validation), `mutmut`.
- **Constraints**: Zero live network calls in CI; zero block/CAPTCHA evasion; strict SSRF defense.

## Constitution Check

- [x] Permitted sources only; no 403/anti-bot/CAPTCHA evasion (ADR 0003)
- [x] `PossiblePriceBug` excluded from clean baselines (ADR 0005)
- [x] `Decimal` math preserved in historical statistics and anomaly ratios (ADR 0004)
- [x] Unsettled choices (HTTP client/robots parser, SQLite migrations) gated on owner `decision:` issues (Principle VI)

## Project Structure

```text
src/uirasu/
├── domain/
│   └── anomaly.py             # Clean baseline stats & historical anomaly detector
├── ports/
│   ├── price_history.py       # PriceHistoryRepository protocol
│   └── http_client.py         # HttpClient & UrlResolver protocols
├── adapters/
│   └── sqlite_repository.py   # SQLite OfferRepository & PriceHistoryRepository
└── gateway/
    ├── __init__.py
    ├── ssrf.py                # IP/CIDR validation & safe redirect policy
    ├── rate_limit.py          # Per-domain token bucket & Retry-After handling
    ├── robots.py              # RFC 9309 robots.txt policy guard
    ├── cache.py               # ETag / If-None-Match HTTP cache
    ├── metrics.py             # Structured latency/status/cache telemetry
    └── client.py              # EgressHttpGateway composing all guards
```

## Complexity Tracking

No constitution violations. The `gateway/` package is cleanly isolated behind `ports/http_client.py` as mandated by ADR 0003.
