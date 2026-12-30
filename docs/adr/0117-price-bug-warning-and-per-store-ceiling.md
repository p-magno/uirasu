# 0117. Price Bug Warning Wording and Optional Per-Store Price Ceiling

- **Date:** 2026-12-29
- **Status:** Accepted (publish-with-warning direction and 90% extreme-discount threshold; exact wording, optional field, and R$ 5.00 ceiling await owner approval in PR #288)
- **Amends:** ADR 0005 (Possible Price Bug triggers and alert wording)
- **Relates to:** ADR 0001, ADR 0025, ADR 0032

## Context

ADR 0005 classifies an **Offer** as a **Possible Price Bug** from an extreme discount against a
reference price or from explicit pricing-error signals in the text, excludes it from the historical
baseline, and attaches a cancellation-risk warning.

In practice, some pricing mistakes arrive without a reference price and without an explicit `"bug"`
word in the title. Holding or dropping those posts silently would hide genuine opportunities when a
store does honor a price, while publishing them without a warning leaves readers unaware that the
order may be cancelled and refunded. A 60-day measurement of real posts found 7 posts at or below
R$ 5.00 on specific hardware retailers with prices implausible for the products: none appeared
genuine from reading the titles, and it is unknown whether any retailer honored those orders.

## Decision

1. **Publish with a warning instead of holding posts (decided by the owner).** No **Offer** is
   silently withheld as a pricing error; when flagged as a **Possible Price Bug**, it is published
   with its risk warning.
2. **Raise the extreme-discount threshold from `60%` to `90%` below the reference price (decided by
   the owner).** `extreme_discount_percent` becomes `"90"` in `config/examples/classification.toml`
   (89.9% below reference stays a **Promotion**; 90.0% or more is flagged as a **Possible Price
   Bug**).
3. **Proposed `pt-BR` `price_bug_warning` phrase (awaiting owner approval in PR #288):**
   `"Possível bug de preço: a loja pode cancelar o pedido e devolver o valor."`
   The phrasing always says "Possível" (possible): it never asserts that the price is definitely a
   bug and never promises a refund.
4. **Proposed optional `store_max_price` map in `[price_bug]` of `classification.toml` (awaiting
   owner approval in PR #288).** Each entry maps a canonical store identifier (the retailer id used
   by Uirasu) to an inclusive positive `Decimal` ceiling (written as a string, per ADR 0025).
   `PriceBugConfig` loads it into `PriceBugRules`, and `classify_offer` flags any matching
   **Offer** whose price is at or below the ceiling with its own reason in `reasons`, even when no
   reference price or text signal is present.
5. **Keep the field optional and store-agnostic in code.** When `store_max_price` is omitted,
   behavior is identical to before. No retailer names or ceilings are hardcoded in the public
   engine (ADR 0001); the proposed R$ 5.00 ceiling for private deployment configuration comes from
   the 60-day measurement and awaits owner approval.

**User rationale:** On 2026-12-29, the owner decided two things: (1) to publish with a warning
instead of holding posts — in his words: `"caso fosse bug, poderia haver o aviso falando que é bug
no post, e que o pedido pode ser cancelado e valor reembolsado, certo?"`; and (2) to raise the
extreme-discount threshold from 60% to 90% — in his words: `"Os bugs pode considerar 90% de
desconto, isso sim seria desconto considerável"` (the owner gave no additional rationale). The
optional per-store ceiling field, the proposed R$ 5.00 value (derived from the 60-day measurement
where 7 posts had implausible prices for the products, none appeared genuine from reading the
titles, and it is unknown whether any store honored them), and the exact warning wording were not
chosen by the owner yet and await his approval in PR #288.

## Considered Options

- **Publish with an explicit warning and optional `store_max_price` in `classification.toml`
  (proposed):** Keeps every deal visible to readers with clear cancellation/refund expectation,
  isolates flagged outliers from price history and automatic purchasing (ADR 0005), requires zero
  hardcoded store names, and leaves deployments without the field untouched.
- **Hold or drop low-price posts in the collector before the engine:** Prevents readers from seeing
  an error, but hides potential honored deals and moves domain classification out of the engine.
- **A single global price floor across all stores:** Rejected by the 60-day measurement because
  general-merchandise and marketplace stores carry many genuine sub-R$ 5.00 offers.

## Consequences

- Flagged **Offers** automatically inherit all **Possible Price Bug** effects from ADR 0005:
  historical baseline isolation, automatic purchase rejection, the updated warning line in alerts,
  and eligibility for `great_deals_only` general channels.
- Changing or removing a store's ceiling is a one-line edit in `classification.toml`, with no code
  change required.
