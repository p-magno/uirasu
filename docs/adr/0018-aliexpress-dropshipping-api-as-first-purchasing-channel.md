# 0018. AliExpress Dropshipping API as the First Official Purchasing Channel, No Agentic-Commerce Library Yet

- **Date:** 2026-12-10
- **Status:** Accepted
- **Decides:** #69

## Context

ADR 0017 opens purchase levels 2 (the agent places the order, the owner pays) and 3 (the agent pays within caps) only through official channels, and found none open to an individual in Brazil. The official AliExpress Open Platform documentation, read on 2026-12-10, describes a candidate:

- `aliexpress.ds.order.create` creates orders and pays them only when `ds_extend_request.payment.try_to_pay` is `true`; `aliexpress.ds.order.afterpay` pays an order created earlier.
- API Pay charges a PayPal account that the buyer authorized on the Auto-pay page, in USD only, in the countries where AliExpress offers PayPal direct debit at checkout. Since 2026-11-27 every buyer account is eligible to sign up. API Pay has no per-purchase limit of its own.
- Access needs an aliexpress.com account, developer registration on the Open Platform and an app of type Drop Shipping. The documentation does not say whether such an app is approved for an individual in Brazil. Orders shipped to Brazil require a CPF.

Offers shipped from abroad carry federal import tax and state ICMS in the checkout price under the Remessa Conforme program and take weeks to arrive; offers from stock already in Brazil do not. The channel suits low-priced items with margin. Brazilian rules may treat frequent imports bought on an individual's CPF for resale as commercial activity, so the owner's tax setup for resale (for example, registering as MEI) is a precondition outside this ADR.

A survey of agentic-commerce repositories found protocol libraries and specifications, none usable today by an individual buying in Brazil: the UCP Python SDK (Pydantic models for the Universal Commerce Protocol), AP2 (mostly specification and samples; signed purchase mandates), ACP (merchant side, for selling inside ChatGPT), Visa Trusted Agent Protocol (agents registered with Visa) and cryptocurrency payment protocols such as x402.

## Decision

1. **AliExpress is the first official channel, starting at level 2** (#70). The adapter creates the order with `try_to_pay` set to `false` and quantity 1. On AliExpress, level 2 means the order waits unpaid in the owner's account and he pays it in the AliExpress app with the payment methods of his checkout, instead of receiving a payment code as ADR 0017 describes for other channels. Level 2 stays off until the Drop Shipping app is approved for the owner's account, which confirms the channel is open to him (the gate of ADR 0017).
2. **Level 3 on AliExpress waits for data.** Auto-pay (`try_to_pay: true` or `aliexpress.ds.order.afterpay`) gets its own issue only after the shadow report (#67) shows a hit rate for AliExpress opportunities that the owner accepts, and only if PayPal direct debit in USD is offered at his checkout. Because API Pay has no per-purchase limit, that issue must also show how spending is capped outside the uirasu, since ADR 0017 expects a payment credential with limits of its own.
3. **Private data stays private.** App key, app secret, tokens, CPF and address live only in the private deployment configuration (ADR 0001). The public repository ships the adapter and a local fake of the API, and every call goes through the egress gateway (ADR 0015).
4. **No agentic-commerce protocol library yet.** The `Purchaser` port stays library-free; a protocol library enters together with the adapter of the first channel that needs it.

**User rationale:** The owner chose AliExpress starting at level 2 and no protocol library for now, without stating reasons. Inferred reasons over the other options: AliExpress is the only official channel found so far that may be open to an individual in Brazil, and it fits the three levels of ADR 0017, so purchasing gets a real channel within the current milestones; starting at level 2 keeps every payment behind his own tap until shadow data proves the hit rate, which is why he approved the ladder. Turning on auto-pay at once would move money before any data, and waiting or never using AliExpress would leave levels 2 and 3 without a channel while he wants the project complete soon. On libraries, his rule from ADR 0014 applies: no Brazilian store speaks UCP or ACP, AP2 is mostly specification, and signed mandates would add work to #66 without a counterpart that checks them.

## Considered Options

- **AliExpress with levels 2 and 3 together:** Fastest autonomous buying, but money moves before any hit-rate data, and USD charges through PayPal carry IOF and exchange spread.
- **No AliExpress for now:** Smaller scope, but levels 2 and 3 stay without a channel until a Brazilian store opens one.
- **Never AliExpress, Brazilian stores only:** Better resale margins on local stock, but no official channel today.
- **UCP Python SDK in an adapter tested against a fake UCP store:** Teaches the protocol used by Google and Shopify, but there is no Brazilian store to use it with, and the specification changed three times in 2026.
- **AP2-style signed mandates without the library:** Tamper-proof limits and a lesson in signatures, but more work in #66 and nobody on the other side verifying the mandate yet.

## Consequences

- **Net Margin** for AliExpress opportunities must use the tax-inclusive checkout price plus shipping, or the radar overstates resale profit.
- The developer app and its access and refresh tokens need upkeep in the private deployment.
- A level 3 issue for AliExpress appears only after #67 produces data, and depends on PayPal direct debit in USD being offered at the owner's checkout and on a spending cap outside the uirasu.
- If the Drop Shipping app is not approved for the owner's account, levels 2 and 3 return to waiting for another official channel.
- A Brazilian store that adopts UCP or ACP reopens the library question with a real counterpart.
