# 0020. Provider-Agnostic `AsyncEnricher` and OpenAI-Compatible HTTP Client over the Egress Gateway

- **Date:** 2026-12-10
- **Status:** Accepted
- **Amended by:** ADR 0103
- **Decides:** #6

## Context

ADR 0008 places optional Stage 3 LLM enrichment strictly outside the Phase 1 critical latency path: a **Publisher** delivers deterministic essentials immediately and later updates the message in place (`Publisher.edit`) once asynchronous enrichment completes. `v0.3.0` also ships a reproducible benchmark comparing Rules, trained ML, and LLM enrichment (#45).

ADR 0013 assigns Pydantic v2 to adapter edges (including structured LLM output validation), and ADR 0015 establishes an `aiohttp`-based Egress HTTP Gateway behind `HttpClient` for per-domain rate limiting, `Retry-After`, timeouts, SSRF guards, and structured metrics. An LLM provider and Python client strategy had to be chosen without locking the engine to one vendor, leaking private data, or circumventing provider rate limits.

## Decision

1. **Provider-agnostic `AsyncEnricher` port** (#44). Application code depends only on an async `AsyncEnricher` protocol that receives structured **Offer** data and returns a validated enrichment result, degrading cleanly on timeout or error without affecting Phase 1 publication (ADR 0008).
2. **Single OpenAI-compatible HTTP adapter routed through the Egress HTTP Gateway.** One thin HTTP adapter implements `AsyncEnricher` against OpenAI-compatible chat/responses endpoints, sending every request through the `v0.2.0` `HttpClient` / Egress HTTP Gateway (ADR 0015) rather than depending on a vendor SDK. Configuration selects the base URL, model name, and credentials (stored exclusively in the private deployment per ADR 0001), so the same adapter works against local Ollama as well as cloud providers (OpenAI, Gemini's OpenAI-compatible endpoint, DeepSeek, or other compatible endpoints).
3. **Structured output validation at the adapter edge.** JSON payloads returned by the model are validated with Pydantic v2 models in the adapter (ADR 0013) before reaching application or formatting code; malformed output is logged and treated as an enrichment failure without disrupting Phase 1.
4. **Scoped loopback opt-in for local Ollama.** Because the production Egress Gateway blocks non-public IP ranges by default (ADR 0015), reaching a local Ollama endpoint is allowed only through explicit opt-in configuration scoped to the LLM adapter's configured local base URL, never by relaxing SSRF checks on retailer or external URLs.
5. **Strict rate-limit compliance.** HTTP `429` and `Retry-After` responses flow through the Egress Gateway and the routing/budget policy (ADR 0021); the adapter never rotates keys or switches providers/models to circumvent quotas.

**User rationale:** The owner chose a provider-agnostic `AsyncEnricher` port backed by a single OpenAI-compatible HTTP client routed through the `v0.2.0` Egress HTTP Gateway. Reasons over the other options: it eliminates vendor lock-in while letting the same code run free offline tests against local Ollama and live cloud calls via configuration alone; sending calls through the existing Egress Gateway keeps timeouts, observability, and strict `429` / `Retry-After` compliance in one place without pulling a vendor SDK or a second HTTP client (consistent with ADRs 0014 and 0015). Choosing `google-genai`, `openai`, or `anthropic` directly would couple the primary adapter to one provider (and require paid credits for live cloud benchmark runs with the commercial SDKs); a local-only Ollama adapter would require local GPU hardware everywhere and block cloud usage, whereas the OpenAI-compatible adapter already supports Ollama out of the box.

## Considered Options

- **Official Google Gemini SDK (`google-genai`):** First-class Gemini structured outputs and async support, but ties the primary adapter to one vendor and its free-tier terms.
- **Official OpenAI (`openai`) or Anthropic (`anthropic`) SDK:** Mature typed SDKs with structured-output helpers, but single-vendor adapters that bring their own HTTP stack (`httpx`) and require paid API credits for live runs.
- **Local-only LLM via Ollama:** Zero per-token cost and full data privacy, but requires local GPU hardware, cannot run live in CI, and is already covered by the chosen OpenAI-compatible adapter.

## Consequences

- No third-party LLM SDK enters `pyproject.toml`, keeping the dependency tree lean and avoiding a second HTTP client alongside `aiohttp` (ADR 0015).
- Vendor-specific conveniences outside the OpenAI-compatible protocol are not used unless a dedicated adapter is added behind `AsyncEnricher` later.
- Integration tests run 100% offline against `aiohttp`'s local test server or a fake `AsyncEnricher` / `HttpClient`, with zero live credentials required.
- Any local Ollama loopback opt-in must remain strictly scoped to the configured LLM endpoint and be paired with sabotage tests confirming retailer/external URL resolution still blocks loopback and private ranges (ADR 0015).
