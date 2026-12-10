# 0021. Pure-Python `ModelRouter`, SQLite/In-Memory Cache, and `BudgetGuard` Behind a Port

- **Date:** 2026-12-10
- **Status:** Accepted
- **Decides:** #56

## Context

Once Stage 2 supervised ML (ADR 0019) and Stage 3 asynchronous LLM enrichment (ADR 0020) are enabled in `v0.3.0`, sending every **Offer** directly to a strong LLM would create avoidable API spend and hit provider rate limits. Many offers are already classified with high confidence by local TF-IDF at zero cost, and identical **Product Keys** recur across sources within short windows. In addition, compliance with provider terms requires that an HTTP `429` pause the enrichment round instead of hopping across models or providers to circumvent quotas.

The project needed to decide whether to build model routing, response caching, and daily spend caps in pure Python behind a port, adopt a routing library such as `LiteLLM`, or offload routing and caching to a hosted external gateway.

## Decision

1. **Pure-Python `ModelRouter` in the application layer behind a port** (#61):
   - **Zero-cost local short-circuit:** offers classified by local TF-IDF (ADR 0019) with confidence at or above the configured threshold skip LLM calls entirely.
   - **Cheap-to-strong escalation:** below that threshold, enrichment calls the configured cheaper model first and escalates to a stronger model only when confidence stays below the escalation threshold.
2. **Response cache (`EnrichmentCache`) keyed by `Product Key` with TTL.** Defined behind a port with an in-memory adapter for unit tests and a SQLite adapter reusing the existing database and forward-only migrations (ADR 0014), avoiding duplicate LLM calls for repeated offers of the same **Product**.
3. **Hard daily `BudgetGuard`.** Computes estimated daily spend from observed token usage and configured per-model pricing; once the daily USD cap is reached, further LLM calls are blocked while Phase 1 deterministic publishing remains uninterrupted (ADR 0008).
4. **Explicit `429` pause without quota circumvention.** On HTTP `429` or quota exhaustion, the router pauses the enrichment round respecting `Retry-After` and never switches models, accounts, or providers to bypass rate limits.

**User rationale:** The owner chose a pure-Python `ModelRouter`, SQLite/in-memory cache, and `BudgetGuard` behind a port. Reasons over the other options: it avoids pulling a heavy third-party routing library into the dependency tree (consistent with ADR 0014), keeps routing decisions, cache hits, daily cap enforcement, and `429` pauses 100% deterministic in offline unit tests, and makes the no-quota-circumvention rule an explicit invariant in owned code rather than a library configuration flag; implementing the cost-control layer directly also teaches LLM system economics from first principles. `LiteLLM` brings a large dependency with frequent breaking changes and risks accidental model-hopping fallbacks on `429` if misconfigured; a hosted external gateway (`OpenRouter` or Cloudflare AI Gateway) introduces an extra network hop, added latency, and vendor lock-in for controls that a small local module handles cleanly.

## Considered Options

- **`LiteLLM` Python SDK / Router:** Unified interface across many providers with built-in budgets and fallbacks, but a heavy dependency with frequent breaking changes and risk of accidental quota-circumvention fallback when misconfigured.
- **External hosted gateway (`OpenRouter` / Cloudflare AI Gateway) + local cache:** Offloads billing and caching operations, but adds an external network hop, latency, and vendor dependency.

## Consequences

- Per-model token pricing tables, cache TTLs, and confidence thresholds live in external TOML configuration and must be updated when provider pricing changes.
- Unit tests (`test_high_confidence_tfidf_skips_llm`, `test_cache_hit_avoids_duplicate_llm_call`, `test_budget_guard_stops_when_daily_cap_reached`, `test_429_stops_round_without_model_hopping`) run 100% offline and deterministically without mocking third-party router internals.
- SQLite cache persistence uses ADR 0014's numbered forward-only migrations, requiring no extra database service.
- Moving routing or caching to a hosted gateway later only swaps the adapter behind the port.
