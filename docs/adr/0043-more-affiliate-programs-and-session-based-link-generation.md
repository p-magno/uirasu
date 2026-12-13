# 0043. More Affiliate Programs and Session-Based Link Generation for Mercado Livre and Magalu

- **Date:** 2026-12-12
- **Status:** Accepted
- **Amended by:** ADR 0061
- **Amends:** ADR 0003 (item 2, narrowly)

## Context

`v0.3.0` already plans Affiliators for Shopee, Awin and Amazon (#46). Many deals in the monitored channels point to AliExpress, Mercado Livre and Magalu. AliExpress has an official affiliate API. Mercado Livre and Magalu publish no affiliate-link API: their links come from each program's panel (Mercado Livre also has an official browser extension), and community tools generate them with the affiliate's own logged-in session.

## Decision

1. **AliExpress Affiliator** over the official AliExpress affiliate API (link generation and order reports).
2. **Mercado Livre and Magalu Affiliators** generate links automatically, in this order of preference:
   1. building the link from parameters copied once from the owner's panel (for example Mercado Livre's `matt_tool` / `matt_word` tags), when the program attributes such links;
   2. otherwise, calling the program's own link generator **with the owner's logged-in session**.
3. **Guardrails** for the session-based path:
   - each program's affiliate terms are read before any code; a clause against automation goes back to the owner before building;
   - the owner logs in himself; the session cookie lives only in the private deployment, in a file readable by the owner alone (permission 600);
   - the adapters live in the private repository (ADR 0001);
   - low request rate; any CAPTCHA, block or HTTP 429 stops the adapter, never a workaround (no stealth browser, no fingerprint changes, no proxies);
   - when the adapter is stopped, the Offer still goes out with its **Canonical URL** (no tag) or the owner pastes the link by hand.
4. ADR 0003 item 2 stays as it is for storefront scraping; this ADR only adds the owner's own affiliate panels, used at a low rate and stopping at any block.

**User rationale:** The owner wants every major Brazilian store to go out automatically with his tag, as community tools already do, so Mercado Livre and Magalu offers, which are a large share of the channels' deals, earn commission without manual pasting. Generating those links by hand would leave them manual or untagged, and keeping only the three planned programs would also postpone AliExpress. He accepts the risk to his own affiliate accounts under the guardrails above.

## Considered Options

- **AliExpress automatic; Mercado Livre and Magalu pasted by hand:** no account risk, but those offers depend on manual work or go out untagged.
- **Only Shopee, Awin and Amazon:** least work, AliExpress waits.

## Consequences

- If a program's terms forbid automated link generation, the owner decides again before that adapter is built.
- A stopped session adapter degrades to untagged links instead of failing the publication.
