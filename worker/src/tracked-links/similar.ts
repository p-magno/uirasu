/** What the page of an old Tracked Link knows about a pushed Offer (ADR 0110, ADR 0112). */
export interface PublishedOffer {
  readonly title: string;
  readonly priceText: string;
  readonly link: string | null;
  readonly previewUrl: string | null;
  readonly firstSeenAt: string;
  readonly updatedAt: string;
}

/** Most options a page shows. */
export const MAX_OPTIONS = 6;

/** Portuguese words of three letters or more that say nothing about a product. */
const STOP_WORDS = new Set("com das dos nas nos para pela pelo por que sem seu sua uma".split(" "));

function wordsOf(title: string): string[] {
  const plain = title.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
  return plain.match(/[\p{L}\p{N}]+/gu) ?? [];
}

/** The words of a title that tell products apart, such as `teclado` or `1tb`; no accents. */
export function significantWords(title: string): Set<string> {
  const significant = wordsOf(title).filter(
    (word) => (word.length > 2 || (word.length === 2 && /\d/.test(word))) && !STOP_WORDS.has(word),
  );
  return new Set(significant);
}

/** What makes two Offers the same product: the same clean address, or the same words in the title. */
function identitiesOf(offer: PublishedOffer): string[] {
  const address = offer.previewUrl ?? offer.link ?? "";
  const url = URL.canParse(address) ? new URL(address) : null;
  return [
    url === null ? address : `${url.host}${url.pathname}${url.search}`,
    wordsOf(offer.title).join(" "),
  ].filter((identity) => identity !== "");
}

/**
 * Picks what to show beside an old product: the candidates whose titles share more significant
 * words with it, then the newest. Never the product itself, and never the same product twice.
 */
export function selectSimilar<T extends PublishedOffer>(
  original: PublishedOffer,
  candidates: readonly T[],
): T[] {
  const words = significantWords(original.title);
  const ranked = candidates
    .map((offer) => ({
      offer,
      shared: [...significantWords(offer.title)].filter((word) => words.has(word)).length,
    }))
    .sort(
      (a, b) =>
        b.shared - a.shared || Date.parse(b.offer.firstSeenAt) - Date.parse(a.offer.firstSeenAt),
    );
  const seen = new Set(identitiesOf(original));
  const chosen: T[] = [];
  for (const { offer } of ranked) {
    const identities = identitiesOf(offer);
    if (chosen.length < MAX_OPTIONS && !identities.some((identity) => seen.has(identity))) {
      chosen.push(offer);
      identities.forEach((identity) => seen.add(identity));
    }
  }
  return chosen;
}
