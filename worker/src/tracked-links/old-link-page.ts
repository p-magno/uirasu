import type { TrackedLinkPath } from "./path";
import type { PublishedOffer } from "./similar";

type Shown = Pick<PublishedOffer, "title" | "priceText" | "firstSeenAt" | "updatedAt">;

/** Colors of docs/DESIGN-SYSTEM.md; no external font, image or script. */
export const STYLE = `
body{margin:0;background:#F5F0E6;color:#1D1B17;font:1.125rem/1.5 Newsreader,Georgia,"Times New Roman",serif;overflow-wrap:anywhere}
header{background:#0D1718;color:#CBD4DF;font-style:italic;font-size:1.5rem}
header p,main,footer{max-width:40rem;margin:0 auto;padding:1rem}
h1{font-size:1.75rem;font-weight:500;line-height:1.25;margin:.25rem 0 1rem}
h2{font-size:1.375rem;font-weight:600;margin:0 0 .5rem}
p{margin:0}
.store{color:#575044;font-style:italic}
.price{font-size:2.25rem;font-weight:700;line-height:1.2}
.date{color:#575044;font-size:1rem}
.notice{border:solid #1D1B17;border-width:1px 0;margin:1.25rem 0;padding:.75rem 0}
a{color:#1D1B17}
a:focus-visible{outline:3px solid #0A6B4A;outline-offset:3px}
.button{display:block;background:#1D1B17;color:#F5F0E6;padding:.875rem 1rem;text-align:center;text-decoration:none;font-weight:600}
section{border-top:2px solid #1D1B17;margin-top:2.5rem;padding-top:1rem}
ul{list-style:none;margin:0;padding:0}
li{position:relative;min-height:2.75rem;border-bottom:1px solid #1D1B17;padding:.75rem 0}
li a{display:block;padding:.25rem 0}
li a::after{content:"";position:absolute;inset:0}
li .price{font-size:1.25rem}
footer{color:#575044;font-size:1rem}
`;

const REL = 'rel="sponsored nofollow noopener"';

const ENTITIES: Readonly<Record<string, string>> = {
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#39;",
};

/** Makes any text safe inside an element or a quoted attribute. */
export function escapeHtml(text: string): string {
  return text.replace(/[&<>"']/g, (character) => ENTITIES[character] ?? "");
}

const DAY = new Intl.DateTimeFormat("pt-BR", {
  timeZone: "America/Sao_Paulo",
  day: "2-digit",
  month: "2-digit",
  year: "numeric",
});

const dayOf = (time: string): string => DAY.format(new Date(time));

/** `ali-express` as a reader sees it: `Ali Express`. */
function storeName(slug: string): string {
  return slug.replace(/(^|-)([a-z])/g, (_match, hyphen: string, letter: string) => {
    return (hyphen && " ") + letter.toUpperCase();
  });
}

/** The address of a Tracked Link, safe inside an attribute whatever was stored. */
const pathOf = ({ store, code }: TrackedLinkPath): string => escapeHtml(`/${store}/${code}`);

function published(firstSeenAt: string, updatedAt: string): string {
  const [first, last] = [dayOf(firstSeenAt), dayOf(updatedAt)];
  const update = first === last ? "" : `, atualizado em ${last}`;
  return `<p class="date">Publicado em ${first}${update}</p>`;
}

const price = (offer: Shown): string => `<p class="price">${escapeHtml(offer.priceText)}</p>`;

function option(offer: Shown & TrackedLinkPath): string {
  return `<li>
<a href="${pathOf(offer)}" ${REL}>${escapeHtml(offer.title)}</a>
<p class="store">${escapeHtml(storeName(offer.store))}</p>
${price(offer)}
${published(offer.firstSeenAt, offer.updatedAt)}
</li>`;
}

/**
 * The page an old Tracked Link opens (ADR 0112): the original product, the price as it was
 * published, the notice that it may have changed, current options, and a line that the links are affiliate links. It never says that the
 * offer ended, because the Worker does not know. Without the Offer (`null`) it names the store.
 */
export function oldLinkPage(
  link: TrackedLinkPath & { readonly createdAt: string },
  offer: Shown | null,
  options: readonly (Shown & TrackedLinkPath)[],
): string {
  const store = storeName(link.store);
  const title = escapeHtml(offer?.title ?? `Produto da loja ${store}`);
  const facts =
    offer === null
      ? published(link.createdAt, link.createdAt)
      : `${price(offer)}\n${published(offer.firstSeenAt, offer.updatedAt)}`;
  const section =
    options.length === 0
      ? ""
      : `<section aria-labelledby="options">
<h2 id="options">Outras opções atuais</h2>
<ul>
${options.map(option).join("\n")}
</ul>
</section>
`;
  return `<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${title} · Uirasu</title>
<style>${STYLE}</style>
</head>
<body>
<header><p>Uirasu</p></header>
<main>
<p class="store">${escapeHtml(store)}</p>
<h1>${title}</h1>
${facts}
<p class="notice">O preço pode ter mudado desde a publicação. Confira o valor na loja.</p>
<a class="button" href="${pathOf(link)}?go=1" ${REL}>Ver na loja</a>
${section}</main>
<footer><p>Os links desta página são de afiliado: podemos receber comissão pela compra, sem custo a mais para você.</p></footer>
</body>
</html>
`;
}
