# Implementation Plan: v0.4.0 — Distribution in Brazil

**Branch**: `004-v0-4-distribution-in-brazil` | **Date**: 2026-12-12 | **Spec**: [spec.md](./spec.md)

## Summary

Reach Brazilian audiences beyond the Telegram channels: more affiliate programs with attribution, facts-only republication of monitored channels with provenance, Perks, a Storefront with Tracked Links on a Cloudflare Worker, commission import and a private dashboard, the Offer Score, Offer Cards, a Buffer publisher and the Offer Outbox.

## Technical Context

- **Language/Version**: Python 3.11+ for the engine; TypeScript for the Worker (ADR 0055).
- **Primary Dependencies**: `v0.2.0` Egress HTTP Gateway for every outbound call (ADR 0015); FastAPI only in an optional extra for the dashboard (ADR 0047); Pillow in the optional extra `uirasu[cards]` (ADR 0056); the Worker starts on `workers.dev` (ADR 0057).
- **Storage**: engine SQLite (ADR 0014); Cloudflare D1 for Storefront Offers and clicks (ADR 0045).
- **Testing**: `pytest`, `Hypothesis` for the Offer Score, contract tests per Affiliator and Publisher, mock servers for Buffer, the Worker push API and report APIs; `mutmut`.

## Constitution Check

- [x] Permitted sources and no block evasion, with the narrow ADR 0043 exception and its guardrails (ADR 0003)
- [x] Self-referral guard kept, now with Attribution Tags (ADR 0006)
- [x] Undecided libraries and services go to `decision:` issues (`D008`–`D010`)

## Project Structure

```text
src/uirasu/
├── affiliators/        # aliexpress.py (public); mercadolivre / magalu live in the private repo
├── attribution/        # attribution tags, report importers
├── provenance/         # Source Provenance report
├── scoring/            # Offer Score
├── media/              # official images, Offer Cards
├── publishers/         # storefront.py (push to Worker), buffer.py, outbox.py
└── dashboard/          # optional extra uirasu[dashboard]
worker/                 # Storefront + Tracked Links (TypeScript, ADR 0055)
```
