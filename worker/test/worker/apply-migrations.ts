import { applyD1Migrations } from "cloudflare:test";
import { env } from "cloudflare:workers";
import { beforeEach } from "vitest";

// Each test starts from an empty local D1 with the current migrations.
beforeEach(async () => {
  await env.DB.batch(
    ["clicks", "tracked_links", "offers", "push_nonces", "d1_migrations"].map((table) =>
      env.DB.prepare(`DROP TABLE IF EXISTS ${table}`),
    ),
  );
  await applyD1Migrations(env.DB, env.TEST_MIGRATIONS);
});
