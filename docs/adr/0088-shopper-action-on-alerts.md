# 0088. Shopper action on alerts

- **Date:** 2026-12-17
- **Status:** Accepted
- **Decides:** #212
- **Relates to:** ADR 0031, ADR 0043, ADR 0064, ADR 0084

## Context and decision

ADR 0084 lets an alert open a store or a cart while the shopper places and pays for the
order. Three choices were left to the owner, who decided:

**How the action travels: a new optional `action` field on `AlertMessage`** with the URL,
its kind (product or cart) and the reason. A Publisher that knows the field writes an honest
label ("Abrir na loja" or "Abrir carrinho"); one that does not keeps using `link`, which
always equals `action.url`. The shopper is never sent to a cart under a "see offer" label,
and retailers with a cart link can be added later without another contract change.

**Which retailers open a cart: none for now.** Research over the 28 recognized retailers
found no current official cart link that can be built from what an offer carries (README,
"Shopper action"). The list of cart builders stays empty; a retailer enters only with an
official source recorded in the README and a test. Every action opens the product page.

**When an offer is stale: after 6 hours.** Flash deals last hours. An offer seen more than
6 hours before the alert is built (a delayed queue or a Phase 2 edit) opens the product page,
never a cart, and warns "O preço pode ter mudado; confira na loja."

**A link that already is a cart.** Some offers arrive from the source as a cart link
(the VTEX `/checkout/cart/add` path, such as Copag), with no product page. The owner
decided to label them honestly as a cart; past 6 hours they still open the cart, with the
warning, because there is no product page to open instead and the store's cart shows the
current price.

## Alternatives and consequences

Reusing `link` for a cart needs no contract change but would label a cart as "see offer".
A list of actions offers product and cart side by side, with more contract and cases while
no retailer has a cart. Accepting the VTEX platform document only for links that already
carry a SKU covers one store; the legacy Amazon form has no live documentation and no tag.
A 24-hour window or the deduplication window would warn later or tie two rules together.

The contract grows by one optional field, and the private Telegram Publisher needs a change
to show the new label. Uirasu still only builds a URL: it never orders, submits credentials
or marks a purchase.
