# Spike: Mercado Livre and Magalu link generation (#134)

- **Date:** 2026-12-13
- **Decides nothing by itself:** ADR 0043 sends any clause against automated link generation back to the owner before
  #135 is built. This note records what the programs' public pages say.

## Mercado Livre — "Programa de afiliados e criadores"

Source: the program's terms at `mercadolivre.com.br/ajuda/30228` (read 2026-12-13 in a normal browser session, without
login; automated fetches of the program pages get HTTP 403).

| Topic | What the terms say (clause) | Effect on uirasu |
|---|---|---|
| What counts as an affiliate link | Special Links are URLs provided by Mercado Livre or generated automatically by a system Mercado Livre defines (1.6). | Links built by hand from panel parameters are not provided by Mercado Livre. |
| Changing links | No shorteners, no editing or modifying Special Links, nothing that hides that the link belongs to Mercado Livre (1.8). | Mercado Livre links can never go through the Tracked Links of ADR 0045; they keep their own link (the ADR 0045 fallback). |
| Automation | No automated scraping or data extraction to access, consult or collect Mercado Livre information (4.3 c); sales where software, APIs, robots or extensions are used improperly are not paid (3.1.2 c); using technology to get around the site's controls is fraud and can exclude the affiliate (2.5.2). | Driving the panel's link generator with the owner's session (ADR 0043 path 2) conflicts with these clauses. |
| Channels | Groups on WhatsApp and Telegram are recognized for "offer publishers" (2), but only the media the affiliate declared before starting count (1.3). | The owner's public Telegram channels must be declared in the program. |
| Self-purchase | Purchases through the affiliate's own links, or by linked accounts, are not paid (3.1.2 a). | Same rule as ADR 0006. |
| Accounts | One active account per affiliate (1.2.1). | — |
| Payment | Minimum R$ 30 from at least 3 distinct buyers (3.2); sales validated by the end of the following month and paid within 60 days to Mercado Pago (3.3). | Commission import (#143) must expect this delay. |
| Attribution window | The purchase must happen within 24 hours of the click (1.6). | — |

## Magalu — "Parceiro Magalu"

Sources: `parceiromagalu.com.br`, `/divulgador` and `/divulgador/tudo-sobre-comissionamento` (read 2026-12-13).

- The public pages describe a store inside the partner panel whose product links the partner shares, including in
  messaging apps; no link generator, extension or API is described, and no example link format is shown.
- Commission from 1% to 12% by category, seller and partner level; minimum R$ 50; paid twice a month to a bank account
  under the same CPF.
- **The program's rules (regulamento) are not linked from the public pages**; they are probably inside the logged-in
  panel. `magazinevoce.com.br` answers automated reads with a CAPTCHA, which is not bypassed.
- Still open: whether links can be built from a product URL and what the rules say about automation, groups and
  self-purchase. The owner reads the regulamento in his panel (or opens it for a read in his browser).

## Outcome

- Mercado Livre: the parameter-built path and the session path of ADR 0043 both conflict with the terms (1.6, 1.8,
  2.5.2, 3.1.2 c, 4.3 c). Per ADR 0043, the owner decides again before #135.
- Magalu: blocked until the regulamento is read.
