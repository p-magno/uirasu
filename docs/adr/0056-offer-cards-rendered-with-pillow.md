# 0056. Offer Cards Rendered with Pillow

- **Date:** 2026-12-12
- **Status:** Accepted
- **Decides:** #131

## Context

ADR 0049 has the engine render **Offer Cards**: the program's official product image with the price and the owner's brand.

## Decision

Offer Cards are rendered with Pillow inside the engine, in the optional extra `uirasu[cards]`, never in the core.

**User rationale:** The owner chose Pillow because it is a mature library that runs on his PC and in CI with nothing external and is testable with pytest. A headless browser taking screenshots of HTML would add a browser of about 150 MB and slow each card, SVG templates converted with cairosvg need a system library that is hard to install on the Windows PC, and rendering in the Worker at each visit would depend on the Worker and fetch store images per visit against each program's caching rules.

## Considered Options

- **HTML screenshot with a headless browser (Playwright):** CSS design like the Storefront, heavy and slow.
- **SVG template with cairosvg:** vector templates, system library hard on Windows.
- **Rendering in the Worker on demand:** nothing stored, but fetches images per visit.

## Consequences

- Text layout is positioned by code; card tests compare size and drawn regions, not pixels.
