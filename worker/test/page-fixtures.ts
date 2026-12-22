/** The line at the foot of every page of an old Tracked Link (ADR 0112). */
export const AFFILIATE_NOTICE =
  "Os links desta página são de afiliado: podemos receber comissão pela compra, sem custo a mais para você.";

/** The words a reader sees on a page, without its tags and style. */
export function text(html: string): string {
  return html
    .replace(/<head>.*<\/head>/s, " ")
    .replace(/<[^>]*>/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}
