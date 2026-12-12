# 0032. Alert Text Comes From a Catalog per Locale

- **Date:** 2026-12-12
- **Status:** Accepted
- **Decides:** #26

## Context

Alerts are read by people in each **Market**'s language. `v0.1.0` serves Brazil (`pt-BR`); `v0.4.0` adds Portugal, Europe, and the United States with localized templates (ADR 0010, issue #50).

## Decision

Every phrase an alert uses comes from a **text catalog** per locale: one Python module per locale in `src/uirasu/formatting/`, holding the phrases by key, with only `pt-BR` filled in `v0.1.0`. The Formatter picks the catalog from the Offer's Market locale; a missing phrase is an error caught by tests, never a silent fallback.

**User rationale:** The owner chose a catalog per locale (j2) over fixed Portuguese text in the code (j1) and English alerts (j3) so the Brazilian channels get Portuguese alerts now, and the markets planned for `v0.4.0` only add catalogs instead of pulling every phrase out of the code.

## Considered Options

- **Portuguese fixed in the code:** fastest now; `v0.4.0` would have to move every phrase out of the code.
- **English alerts, like the repository:** one language everywhere, but the Brazilian channels would get alerts in English.

## Consequences

- Adding a locale is adding one module and its tests; no new dependency or file format.
- Tests check that every locale defines every phrase key.
