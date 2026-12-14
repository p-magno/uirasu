# 0065. The Resolver Reads the Store Link Without Visiting It

- **Date:** 2026-12-14
- **Status:** Accepted
- **Amends:** ADR 0006 (Stage 1, how a short link is resolved)

## Context

The Telegram Source on the PC (modo ensaio) published nothing between 2026-12-13 and 2026-12-14: of 30 posts read, 24 were skipped because the gateway, following the short affiliate link to its destination, reached a store path that the store's `robots.txt` disallows. For example, `shopee.com.br/robots.txt` has `Disallow: *utm_source=an_`, which is exactly the destination of every Shopee affiliate link. The resolver only needs the destination's address to build the Canonical URL; it never needed the page.

A sample of 36 short links taken on 2026-12-14 showed where they point: Shopee links lead mostly to the voucher wallet or the cart (coupon posts, no product), sometimes to a product page; Mercado Livre links (`meli.la`, `mercadolivre.com/sec`) lead to the affiliate's social profile or list, not to a product.

## Decision

1. The resolver follows a short link only while the next address is not yet a store product link. When the `Location` of a redirect is a product link the canonicalizer recognizes (a retailer and a native id), the resolver takes it from the header and does not request it. The store page and its `robots.txt` are not visited.
2. A link that is already a product link is canonicalized with no request at all.
3. Every address the resolver does request (the shortener, or a non-product address such as a cart or a profile page) still goes through the gateway with its SSRF, `robots.txt`, and rate-limit checks, unchanged. A non-product destination that `robots.txt` forbids is still refused.

**User rationale:** It gets the clean product link without opening the product page.

## Considered Options

- **Keep skipping these offers until the official APIs (#40, #41, #46):** no change, but almost nothing would reach the channels before the affiliate accounts are approved.

## Consequences

- Short links that point to a product (Shopee `-i.<shop>.<item>`, Amazon `/dp/`, and the other retailers in `domain/url.py`) resolve with one request to the shortener.
- Coupon posts (voucher wallet, cart) and Mercado Livre profile links still resolve to no product and are skipped; this record does not change that.
- `EgressHttpGateway.fetch` gains an optional `stop_before` predicate; the `HttpClient` port is unchanged.
- Since #184 the resolver also tries `GET` when `HEAD` arrives nowhere (`link.amazon` answers `HEAD` with 404), and it raises `UnresolvedLinkError` instead of handing back a link that did not reach a store page (an error status, or a 200 off any recognized store, such as a shortener that redirects with JavaScript): such a link may carry another affiliate's id.
