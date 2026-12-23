# 0113. One Tap and Shadow Purchases First, Nubank for AIs as the Next Purchasing Channel

- **Date:** 2026-12-23
- **Status:** Accepted
- **Amends:** ADR 0017 (item 2, one tap as the first feature shipped), ADR 0018 (items 1 and 2, AliExpress as the first official channel)
- **Relates to:** ADR 0004, ADR 0006, ADR 0022
- **Decides:** the first purchasing step of #66 and #67

## Context

ADR 0018 made the AliExpress Dropshipping API the first official purchasing channel. A second round of research on 2026-12-22, with proposals from four AI providers compared side by side, changed the facts behind it:

- The Brazilian customs authority (Receita Federal) says that an individual may not import goods by international parcel when quantity, frequency, nature or variety suggest a commercial purpose; a company may, up to USD 150,000 a year. The 0% import tax up to USD 50 in the Remessa Conforme program applies only to parcels sent to individuals. Goods shipped from abroad for resale therefore need a company first; Offers from stock already in Brazil are not imported by the buyer.
- Nubank opened "Nubank para IAs" to its individual customers in Brazil, gradually and with a waiting list. An AI application compatible with MCP prepares a Pix for an online store, and each payment happens only after the customer approves it in the Nubank app. The customer sets a limit per payment and per day in the app, and being inside the limit does not replace the approval. The official page does not say how the AI obtains the Pix code of a store, nor whether a program of the customer's own, such as Uirasu, may connect. None of this was tested.
- Nuvemshop and Shopify now publish official MCP servers that prepare a cart without an account. In 6,690 posts of the private deployment, from 2026-12-13 to 2026-12-22, no Offer from a store the engine recognizes came from either platform, while Amazon and Shopee made up about 80%.
- Paying without the owner's approval is still not open to an individual in Brazil: Visa and Mastercard have pilots with banks.

## Decision

1. **The first step is one tap (#66) together with Shadow Purchases (#67)**, as ADR 0017 describes them. ADR 0017 planned to ship one tap first; now Shadow Purchases start first, because they spend nothing, with caps that are examples and are labelled as such. One-tap alerts wait for the owner's real caps.
2. **Nubank para IAs is the next channel to evaluate**, once the waiting list gives the owner access. Before any adapter, a test must show how a store's Pix code reaches it and whether Uirasu may connect under its terms. If it may not, it stays a tool the owner uses by hand.
3. **AliExpress is no longer the first channel.** #70 waits. Before it restarts, the import rule must be settled (a company, or only Offers from stock already in Brazil) and the Drop Shipping app approved. The limits of ADR 0018 for that adapter stay: `try_to_pay` is `false`, quantity 1.
4. **The owner approves every payment in his bank or store app.** No Uirasu code pays by itself. Level 3 of ADR 0017 stays closed.

The rest of ADR 0017 and ADR 0018 stands: rules in code decide, a language model never accepts an opportunity, there is no browser automation, private data stays in the private deployment, and no protocol library enters before the first channel that needs one.

**User rationale:** One tap needs no purchasing channel, so it can cover every store the radar already sees, and Shadow Purchases show whether the radar finds good purchases before any money moves. Nubank para IAs fits the way the owner wants to pay: it is free, it is open to individuals, the limits live in the bank and outside Uirasu, and each payment still needs his approval. These gains outweigh waiting for an access that opens gradually.

## Considered Options

- **Keep AliExpress as the first channel:** a complete order API, but an individual may not import for resale, the approval of the app is unknown, and AliExpress was 1.1% of the posts.
- **Prepared cart in Nuvemshop and Shopify stores:** official, open today and without credentials, but the radar sees no Offers from them. It becomes interesting again if that changes.
- **One tap only, without Shadow Purchases:** less code, but no measure of the radar before spending.
- **Wait for a card-network agent credential:** the only path to level 3, with no date for individuals in Brazil.
- **Meta Muse or another ready-made agent:** nothing to build, but it does not know the rules, the Net Margin or the history of Uirasu.

## Consequences

- #66 and #67 no longer depend on any purchasing channel being open.
- Three choices remain with the owner: the caps per purchase, day and month; resale as an individual or as a company, before the first resale; and where the purchasing part runs and keeps its records.
- The Uirasu MCP server stays read-only (ADR 0022).

## Sources

Read on 2026-12-22 and 2026-12-23:

- Nubank para IAs: <https://nu-mcp.nubank.com.br/>
- Receita Federal, questions 10.3 and 12.4: <https://www.gov.br/receitafederal/pt-br/assuntos/aduana-e-comercio-exterior/manuais/remessas-postal-e-expressa/topicos/Perguntas_e_Respostas>
- Receita Federal, import tax: <https://www.gov.br/receitafederal/pt-br/assuntos/aduana-e-comercio-exterior/manuais/remessas-postal-e-expressa/topicos/tributacao>
- Nuvemshop Storefront MCP: <https://nuvemshop.dev/ai-agents/storefront-mcp>
- Shopify Shop MCP: <https://shopify.dev/docs/agents/shop-mcp>
