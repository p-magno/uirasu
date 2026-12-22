# 0103. robots.txt Does Not Govern the Configured LLM API

- **Date:** 2026-12-22
- **Status:** Accepted
- **Amends:** ADR 0003 (item 3, for the configured LLM API), ADR 0020
- **Decides:** part of #44

## Context

ADR 0020 sends every enrichment request through the Egress HTTP Gateway, which reads `robots.txt` before each request (ADR 0003). `robots.txt` (RFC 9309) speaks to robots that read websites. The LLM API is called with the owner's own credentials. A provider whose `robots.txt` disallows everything would therefore block a paid API the owner may use. ADR 0062 settled this question for the Telegram Bot API only and left the other APIs open.

## Decision

1. `EgressHttpGateway` accepts an explicit `api_base_url`, off by default. A request skips the `robots.txt` check only when its **initial** URL has exactly the scheme, host and port of that base URL and its path is the base path or lies under it, compared by whole segments (`/v1` does not cover `/v10`). Paths with dot segments, escapes or empty segments are not covered.
2. The base URL must be HTTPS, or the loopback origin already allowed by ADR 0020.
3. A redirect is never exempt: every hop keeps its SSRF and `robots.txt` checks.
4. The SSRF and DNS checks, the per-domain limit, `Retry-After`, the timeouts and the metrics still apply to the API.
5. Only the runner sets the option, on the gateway instance it creates for the LLM, with the `base_url` of `enrichment.toml`. Every other gateway is unchanged.

**User rationale:** The owner approved the exception ("yes, the cloud AI may ignore robots.txt"), following the recommended option. The reasons presented with it were that any provider works and that the limit, the waiting and the metrics stay in one place.

## Considered Options

- **Call the API outside the gateway, as the Telegram Publisher does (ADR 0062):** no exception in the gateway, but the limit, the waiting and the metrics would be written a second time.
- **Keep the block:** no change, but enrichment works only with Ollama or a provider whose `robots.txt` allows the path.

## Consequences

- The security code now holds one exception. Tests, themselves checked by planted defects, cover other hosts, ports, schemes and paths, encoded paths and redirects in both directions.
- It is cheap to undo: remove the option and the line in the runner.
- It is off by default, together with the rest of the enrichment.
