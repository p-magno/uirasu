// Sabotage cases (#141, ADR 0112): an old Tracked Link never sends the visitor to another product,
// never hides that the price may have changed, never says that the offer ended, and never lets a
// pushed text become part of the page.
import { env } from "cloudflare:workers";
import { describe, expect, it } from "vitest";
import { handleTrackedLink } from "../../src/tracked-links/handler";
import { AFFILIATE_NOTICE, text } from "../page-fixtures";

const NOW = new Date("2026-12-22T12:00:00.000Z");
const OLD = "2026-12-01T12:00:00.000Z";
const NEW = "2026-12-22T11:00:00.000Z";
const HOSTILE = `</h1></title></style><script>alert(1)</script><img src=x onerror="alert(1)">'`;

async function store(
  code: string,
  createdAt: string,
  { title = "Teclado Exemplo", url = `https://s.shop.example/${code}`, slug = "shop" } = {},
): Promise<void> {
  await env.DB.batch([
    env.DB.prepare(
      "INSERT INTO tracked_links (store, code, affiliate_url, offer_id, destination, created_at) VALUES (?1, ?2, ?3, ?2, 'storefront', ?4)",
    ).bind(slug, code, url, createdAt),
    env.DB.prepare(
      "INSERT INTO offers (publication_id, revision, schema_version, destination_id, pushed_at, kind, title, price_text, link, niche, warnings, details, tracked_store, tracked_code, first_seen_at, updated_at) VALUES (?1, 1, '1.0.0', 'storefront', ?2, 'promotion', ?3, ?3, ?4, 'n', '[]', '[]', ?5, ?1, ?2, ?2)",
    ).bind(code, createdAt, title, url, slug),
  ]);
}

const visit = async (path: string) =>
  (await handleTrackedLink(new Request(`https://uirasu.example.workers.dev${path}`), env, {
    storeHosts: { shop: ["s.shop.example"], other: ["other.example"] },
    now: () => NOW,
    log: () => undefined,
    waitUntil: () => undefined,
  })) as Response;

describe("old Tracked Link sabotage", () => {
  it("never redirects to a similar product, not even the only one", async () => {
    await store("oldoldol", OLD);
    await store("newnewne", NEW, { title: "Teclado Exemplo novo" });

    const page = await visit("/shop/oldoldol");
    expect(page.status).toBe(200);
    expect(page.headers.get("Location")).toBeNull();
    expect(await page.text()).not.toMatch(/http-equiv/i);

    const button = await visit("/shop/oldoldol?go=1");
    expect(button.headers.get("Location")).toBe("https://s.shop.example/oldoldol");
  });

  it("the period is not ignored in either direction", async () => {
    await store("oldoldol", OLD);
    await store("newnewne", NEW);
    expect((await visit("/shop/oldoldol")).status).toBe(200);
    expect((await visit("/shop/newnewne")).status).toBe(302);
  });

  it("an old link to another store's host gets neither a page nor a redirect", async () => {
    await store("oldoldol", OLD, { url: "https://other.example/x" });
    for (const path of ["/shop/oldoldol", "/shop/oldoldol?go=1"]) {
      expect((await visit(path)).status).toBe(404);
    }
  });

  it("an option that points to another store's host is not offered", async () => {
    await store("oldoldol", OLD);
    await store("newnewne", NEW, { title: "Outro", url: "https://evil.example/x" });
    expect(await (await visit("/shop/oldoldol")).text()).not.toMatch(/newnewne|evil/);
  });

  it("an Offer whose price looks like a mistake is not offered without its warning", async () => {
    await store("oldoldol", OLD);
    await store("newnewne", NEW, { title: "Outro" });
    const list = async () => await (await visit("/shop/oldoldol")).text();
    expect(await list()).toContain("newnewne");
    await env.DB.exec(`UPDATE offers SET warnings = '["Aviso"]' WHERE publication_id = 'newnewne'`);
    expect(await list()).not.toContain("newnewne");
  });

  it("a hostile text of the product or of an option stays text", async () => {
    await store("oldoldol", OLD, { title: HOSTILE });
    await store("newnewne", NEW, { title: `${HOSTILE} novo` });
    const html = await (await visit("/shop/oldoldol")).text();
    expect(html).toContain("newnewne");
    expect(html).not.toMatch(/<script|<img|"alert/);
    expect(html.match(/<\/(h1|title|style)>/g)).toHaveLength(3);
  });

  it("always says that the price may have changed and the links are affiliate, never that the offer ended", async () => {
    await store("oldoldol", OLD);
    await store("newnewne", NEW, { title: "Mouse Exemplo" });
    const pages = [await (await visit("/shop/oldoldol")).text()];
    await env.DB.exec("DELETE FROM offers");
    pages.push(await (await visit("/shop/oldoldol")).text());
    for (const html of pages) {
      expect(text(html)).toContain("O preço pode ter mudado");
      expect(text(html)).toContain(AFFILIATE_NOTICE);
      expect(html).not.toMatch(
        /encerr|acab|esgot|expir|termin|finaliz|indispon|venci|última|corra|aproveite|imperd|\bde R\$/i,
      );
    }
  });
});
