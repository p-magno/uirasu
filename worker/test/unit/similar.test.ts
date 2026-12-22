import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import {
  MAX_OPTIONS,
  type PublishedOffer,
  selectSimilar,
  significantWords,
} from "../../src/tracked-links/similar";

const offer = (id: string, title: string, changes: Partial<PublishedOffer> = {}) => ({
  title,
  priceText: "R$ 10,00",
  link: `https://s.shop.example/${id}`,
  previewUrl: `https://shop.example/p/${id}`,
  firstSeenAt: "2026-12-20T00:00:00.000Z",
  updatedAt: "2026-12-20T00:00:00.000Z",
  ...changes,
});

const original = offer("original", "Teclado Mecânico Exemplo 75% com fio");
const titles = (offers: readonly PublishedOffer[]) => offers.map(({ title }) => title);

describe("significantWords", () => {
  it.each([
    ["Teclado MECÂNICO, sem fio!", ["teclado", "mecanico", "fio"]],
    ["SSD de 1TB para o PC", ["ssd", "1tb"]],
    ["Kit com 12 un. e 5 cabos", ["kit", "12", "cabos"]],
    ["fio fio Fio", ["fio"]],
    ["🦅 — !", []],
  ])("of %j", (title, words) => {
    expect([...significantWords(title)]).toEqual(words);
  });
});

describe("selectSimilar", () => {
  it("puts first the titles that share more words, then the newest", () => {
    const old = { firstSeenAt: "2026-12-19T00:00:00.000Z" };
    const candidates = [
      offer("a", "Monitor novo"),
      offer("b", "Teclado antigo", old),
      offer("c", "Teclado novo"),
      offer("d", "Teclado mecânico compacto", old),
    ];
    const expected = [
      "Teclado mecânico compacto",
      "Teclado novo",
      "Teclado antigo",
      "Monitor novo",
    ];
    expect(titles(selectSimilar(original, candidates))).toEqual(expected);
    expect(titles(selectSimilar(original, candidates.toReversed()))).toEqual(expected);
  });

  it("keeps the order of the database between equals", () => {
    const candidates = [offer("x", "Mouse um"), offer("y", "Mouse dois")];
    expect(titles(selectSimilar(original, candidates))).toEqual(["Mouse um", "Mouse dois"]);
  });

  it.each<[string, PublishedOffer]>([
    ["the same address", offer("original", "Outro nome")],
    [
      "the same address with a fragment",
      offer("z", "Outro", { previewUrl: "https://shop.example/p/original#x" }),
    ],
    [
      "the same address without a preview",
      offer("z", "Outro", { previewUrl: null, link: "https://shop.example/p/original" }),
    ],
    ["the same title written another way", offer("z", "TECLADO mecanico exemplo 75 com fio")],
  ])("leaves out the original product: %s", (_name, same) => {
    expect(selectSimilar(original, [same])).toEqual([]);
  });

  it("shows a product only once, in its best place", () => {
    const candidates = [
      offer("a", "Mouse sem fio"),
      offer("a", "Mouse vertical"),
      offer("b", "MOUSE SEM FIO"),
      offer("c", "Mouse", { previewUrl: "https://shop.example/p?id=1" }),
      offer("d", "Mouse pequeno", { previewUrl: "https://shop.example/p?id=2" }),
    ];
    expect(titles(selectSimilar(original, candidates))).toEqual([
      "Mouse sem fio",
      "Mouse",
      "Mouse pequeno",
    ]);
  });

  it("does not take two titles without letters for the same product", () => {
    const candidates = [offer("a", "🦅"), offer("b", "🎧")];
    expect(selectSimilar(original, candidates)).toHaveLength(2);
  });

  it("survives an address that does not parse", () => {
    const candidates = [offer("a", "Mouse", { previewUrl: "not a url" })];
    expect(selectSimilar(original, candidates)).toHaveLength(1);
  });

  it("shows at most six", () => {
    expect(MAX_OPTIONS).toBe(6);
    const many = Array.from({ length: 9 }, (_, n) => offer(String(n), `Mouse ${String(n)}0`));
    expect(selectSimilar(original, many)).toEqual(many.slice(0, 6));
  });

  it("never adds, repeats or returns the original", () => {
    const some = fc.record({
      id: fc.constantFrom("original", "a", "b", "c", "d", "e", "f", "g", "h"),
      title: fc.string(),
    });
    fc.assert(
      fc.property(fc.array(some, { maxLength: 30 }), (items) => {
        const candidates = items.map(({ id, title }) => offer(id, title));
        const chosen = selectSimilar(original, candidates);
        const addresses = chosen.map(({ previewUrl }) => previewUrl);
        expect(chosen.length).toBeLessThanOrEqual(MAX_OPTIONS);
        expect(new Set(addresses).size).toBe(chosen.length);
        expect(addresses).not.toContain(original.previewUrl);
        expect(chosen.every((one) => candidates.includes(one as (typeof candidates)[0]))).toBe(
          true,
        );
      }),
    );
  });
});
