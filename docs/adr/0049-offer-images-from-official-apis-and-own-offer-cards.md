# 0049. Offer Images from Official APIs and Own Offer Cards

- **Date:** 2026-12-12
- **Status:** Accepted
- **Amended by:** ADR 0064, ADR 0066

## Context

Storefront cards, Pinterest and Threads need an image. Official APIs and feeds deliver licensed product images for some programs; Mercado Livre and Magalu have none, and the stores block robots on their pages.

## Decision

1. Product images come from each program's official API or feed (Shopee, AliExpress, Awin, Amazon once eligible). For stores without one (Mercado Livre, Magalu) the post carries the link and the app's own link preview shows the store's image; nothing is downloaded from storefronts or copied from source posts.
2. The engine also renders an **Offer Card**: the official image with the price and the owner's brand, used where an image stands out (Storefront, Pinterest, Threads). Each program's image rules (editing, overlays, caching time) are read before cards are made for that program; a program that forbids edits gets the plain image.

**User rationale:** The owner wants licensed images through the programs themselves and a branded card that stands out in feeds, as he asked on 07/12/2026 when he mentioned a watermark. Link previews alone would leave image-only networks empty, reading images from store pages fails exactly where stores block robots, and copying the source post's photo would take someone else's work.

## Considered Options

- **Link previews only:** no work, nothing for image-only networks.
- **Images read from store pages where `robots.txt` allows:** covers some stores, fails on Mercado Livre and Amazon.
- **Photos copied from the source post:** easy, but third-party work.

## Consequences

- Image-only outlets receive only Offers from programs with an image source.
- Card rendering needs an image library in an optional extra.
