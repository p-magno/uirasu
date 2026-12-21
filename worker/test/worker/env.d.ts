import type { D1Migration } from "cloudflare:test";
import type { Env } from "../../src/env";

declare global {
  namespace Cloudflare {
    interface Env extends ProvidedEnv {
      TEST_MIGRATIONS: D1Migration[];
    }
  }
}
type ProvidedEnv = Env;
