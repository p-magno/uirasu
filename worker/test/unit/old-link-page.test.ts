import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import { escapeHtml, oldLinkPage, STYLE } from "../../src/tracked-links/old-link-page";
import { AFFILIATE_NOTICE, text as textOf } from "../page-fixtures";

const OFFER = {
  title: "Teclado mecânico Exemplo",
  priceText: "R$ 199,90",
  firstSeenAt: "2026-12-01T12:00:00.000Z",
  updatedAt: "2026-12-01T13:00:00.000Z",
};
const LINK = { store: "example-shop", code: "k3T9xQ2a", createdAt: "2026-12-01T12:00:00.000Z" };
const OPTION = {
  store: "other",
  code: "00000000",
  title: "Mouse Exemplo",
  priceText: "R$ 49,90",
  firstSeenAt: "2026-12-20T12:00:00.000Z",
  updatedAt: "2026-12-20T12:00:00.000Z",
};
const page = (offer: typeof OFFER | null = OFFER, options: (typeof OPTION)[] = []) =>
  oldLinkPage(LINK, offer, options);

describe("escapeHtml", () => {
  it("escapes the five characters that can leave a text or an attribute", () => {
    expect(escapeHtml(`<a href="x" b='y'>&amp;</a>`)).toBe(
      "&lt;a href=&quot;x&quot; b=&#39;y&#39;&gt;&amp;amp;&lt;/a&gt;",
    );
  });
});

describe("oldLinkPage", () => {
  it("shows the product, the price as published, the notice and the button", () => {
    const html = page();
    expect(html).toMatch(/^<!doctype html>\n<html lang="pt-BR">/);
    expect(html).toContain('<meta name="viewport" content="width=device-width, initial-scale=1">');
    expect(html).toContain("<title>Teclado mecânico Exemplo · Uirasu</title>");
    expect(html).toContain("<h1>Teclado mecânico Exemplo</h1>");
    expect(html).toContain(
      '<a class="button" href="/example-shop/k3T9xQ2a?go=1" rel="sponsored nofollow noopener">Ver na loja</a>',
    );
    expect(textOf(html)).toBe(
      "Uirasu Example Shop Teclado mecânico Exemplo R$ 199,90 Publicado em 01/12/2026 O preço pode ter mudado desde a publicação. Confira o valor na loja. Ver na loja " +
        AFFILIATE_NOTICE,
    );
  });

  it("dates the price in São Paulo, and tells when it was updated on a later day", () => {
    const offer = { ...OFFER, firstSeenAt: "2026-12-02T02:59:59.000Z" };
    expect(page({ ...offer, updatedAt: "2026-12-02T02:59:59.500Z" })).toContain(
      ">Publicado em 01/12/2026<",
    );
    expect(page({ ...offer, updatedAt: "2026-12-02T03:00:00.000Z" })).toContain(
      ">Publicado em 01/12/2026, atualizado em 02/12/2026<",
    );
  });

  it("shows no section without options", () => {
    expect(page()).not.toMatch(/<section|<h2|<ul/);
  });

  it("lists each option with its own link, store, price and date", () => {
    const html = page(OFFER, [OPTION, { ...OPTION, code: "11111111", title: "Mouse dois" }]);
    expect(html.match(/<li>/g)).toHaveLength(2);
    expect(html).toContain('<h2 id="options">Outras opções atuais</h2>');
    expect(html).toContain(
      '<a href="/other/00000000" rel="sponsored nofollow noopener">Mouse Exemplo</a>',
    );
    expect(html).toContain('href="/other/11111111"');
    expect(textOf(html)).toContain(
      "Mouse Exemplo Other R$ 49,90 Publicado em 20/12/2026 Mouse dois",
    );
  });

  it("without the Offer, still names the store, the date and the notice", () => {
    expect(textOf(page(null))).toBe(
      "Uirasu Example Shop Produto da loja Example Shop Publicado em 01/12/2026 O preço pode ter mudado desde a publicação. Confira o valor na loja. Ver na loja " +
        AFFILIATE_NOTICE,
    );
    expect(page(null)).toContain("<title>Produto da loja Example Shop · Uirasu</title>");
  });

  it("has one main heading, its landmarks, and a list named by its own heading", () => {
    const html = page(OFFER, [OPTION]);
    for (const tag of ["header", "main", "h1", "section", "ul", "footer"]) {
      expect(html.match(new RegExp(`<${tag}[ >]`, "g")), tag).toHaveLength(1);
      expect(html.match(new RegExp(`</${tag}>`, "g")), tag).toHaveLength(1);
    }
    const name = /<section aria-labelledby="([^"]+)">\s*<h2 id="([^"]+)">/.exec(html);
    expect(name?.[1]).toBe("options");
    expect(name?.[2]).toBe("options");
    expect(html).toMatch(/<\/header>\s*<main>[^]*<h1>[^]*<section[^]*<\/section>\s*<\/main>/);
  });

  it.each<[string, string]>([
    ["without options", page()],
    ["with options", page(OFFER, [OPTION])],
    ["without the Offer", page(null)],
  ])("says in its footer that the links are affiliate links: %s", (_name, html) => {
    expect(html).toMatch(/<\/main>\s*<footer><p>[^<]+<\/p><\/footer>\s*<\/body>/);
    expect(textOf(html).endsWith(AFFILIATE_NOTICE)).toBe(true);
    expect(STYLE).toContain("footer{color:#575044;");
  });

  it("makes the whole option one touch target of at least 44 px", () => {
    expect(STYLE).toContain("li{position:relative;min-height:2.75rem;");
    expect(STYLE).toContain('li a::after{content:"";position:absolute;inset:0}');
  });

  it("escapes the store and the code too, wherever they appear", () => {
    const hostile = { store: `a"><b>`, code: `'&<i>` };
    const html = oldLinkPage({ ...LINK, ...hostile }, null, [{ ...OPTION, ...hostile }]);
    expect(html).not.toMatch(/<b>|<i>/i);
    expect(html).toContain('href="/a&quot;&gt;&lt;b&gt;/&#39;&amp;&lt;i&gt;?go=1"');
    expect(html).toContain('href="/a&quot;&gt;&lt;b&gt;/&#39;&amp;&lt;i&gt;"');
  });

  it("loads nothing and runs nothing", () => {
    const html = page(OFFER, [OPTION]);
    expect(html).not.toMatch(/<script|<img|<link|<iframe|<form|\son\w+=|https?:|url\(|@import/i);
    expect(html).toContain(`<style>${STYLE}</style>`);
  });

  it("any pushed text never creates markup and is shown as it was sent", async () => {
    const hostile = fc.oneof(
      fc.string({ unit: "binary" }),
      fc
        .array(
          fc.constantFrom(
            "<",
            ">",
            '"',
            "'",
            "&",
            "</h1>",
            "<script>",
            "</title>",
            "</style>",
            "<!--",
            " onload=",
            "&lt;",
            "a",
            "`",
            "{{",
          ),
          { maxLength: 12 },
        )
        .map((parts) => parts.join("")),
    );
    const tags = (html: string) => html.match(/<[^>]*>/g);
    const plain = tags(
      page({ ...OFFER, title: "x", priceText: "x" }, [{ ...OPTION, title: "x", priceText: "x" }]),
    );
    await fc.assert(
      fc.property(hostile, hostile, (title, priceText) => {
        const html = page({ ...OFFER, title, priceText }, [{ ...OPTION, title, priceText }]);
        expect(tags(html)).toEqual(plain);
        expect(html).toContain(`<h1>${escapeHtml(title)}</h1>`);
        expect(
          html
            .split(/<style>[^<]*<\/style>/)
            .join("")
            .replace(/<[^>]*>/g, ""),
        ).not.toMatch(/[<>"']/);
      }),
    );
  });
});

// WCAG contrast of the pairs the page uses, read from its own style.
describe("contrast", () => {
  const luminance = (hex: string) => {
    const [r = 0, g = 0, b = 0] = [1, 3, 5].map((at) => {
      const channel = Number.parseInt(hex.slice(at, at + 2), 16) / 255;
      return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  it.each([
    ["ink on paper", "#1D1B17", "#F5F0E6", 7],
    ["muted on paper", "#575044", "#F5F0E6", 4.5],
    ["focus on paper", "#0A6B4A", "#F5F0E6", 3],
    ["feather on graphite", "#CBD4DF", "#0D1718", 7],
  ])("%s", (_name, one, other, least) => {
    expect(STYLE).toContain(one);
    expect(STYLE).toContain(other);
    const [low, high] = [luminance(one), luminance(other)].sort((a, b) => a - b) as [
      number,
      number,
    ];
    expect((high + 0.05) / (low + 0.05)).toBeGreaterThanOrEqual(least);
  });
});
