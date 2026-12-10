# 0023. `TelemetryPort` over OpenTelemetry Python SDK with Optional Langfuse and Arize Phoenix Exporters

- **Date:** 2026-12-10
- **Status:** Accepted
- **Decides:** #55

## Context

`v0.3.0` introduces multiple AI/ML stages across the pipeline: local embeddings (ADR 0016), supervised TF-IDF classification (ADR 0019), asynchronous Phase 2 LLM enrichment (ADR 0020), cost-aware model routing and caching (ADR 0021), and the read-only MCP deal assistant (ADR 0022). Operating and benchmarking these stages requires structured tracing across the pipeline (normalize, TF-IDF, embeddings, Phase 2 LLM, publish) capturing spans, `model`, `input_tokens`, `output_tokens`, `latency_ms` (including p95), `schema_error`, and `cost_usd` (#60).

Tracing must keep zero vendor lock-in, run 100% offline in unit tests, redact any accidental API keys, bot tokens, or private deployment credentials before export (ADR 0001), and never slow down or break Phase 1 deterministic publication (ADR 0008). An observability port and tracing stack had to be chosen.

## Decision

1. **Domain-facing `TelemetryPort` protocol** (`src/uirasu/app/telemetry.py`, #60). Application, enrichment, and routing code emits spans exclusively through `TelemetryPort` with structured fields (`model`, `input_tokens`, `output_tokens`, `latency_ms`, `schema_error`, `cost_usd`), keeping domain and application logic independent of any tracing SDK or vendor.
2. **Deterministic `InMemoryTracer` for offline unit tests.** Provide a zero-dependency `InMemoryTracer` implementing `TelemetryPort` so unit and integration tests assert recorded spans, token/cost accounting, and secret redaction deterministically with no network calls or collector process.
3. **OpenTelemetry Python SDK adapter with environment-configured OTLP exporters for Langfuse and Arize Phoenix.** Package an OpenTelemetry (`opentelemetry-api`, `opentelemetry-sdk`, OTLP exporter) adapter in an optional extra (`uirasu[observability]`, matching ADRs 0016, 0019, and 0022) that exports standard OTel spans via OTLP based purely on environment configuration:
   - **Langfuse** (cloud free tier or self-hosted) via its OTLP endpoint and private deployment credentials (ADR 0001), for managed/self-hosted LLM prompt and cost dashboards.
   - **Arize Phoenix** (local open-source Docker OTLP collector and UI) via a local OTLP endpoint, for fully local trace inspection with zero data leaving the machine.
   - **No-op fallback** when no OTLP exporter endpoint is configured.
4. **Mandatory pre-export secret redaction and fail-open isolation.** Redact API keys, bearer/bot tokens, webhook URLs, and credential patterns from all span attributes before they reach any exporter. Catch and isolate exporter or collector errors so tracing failures never block or break Phase 1 publication (ADR 0008).

**User rationale:** The owner chose `TelemetryPort` backed by the OpenTelemetry Python SDK, `InMemoryTracer` for offline unit tests, and optional environment-configured OTLP exporters supporting both Langfuse and Arize Phoenix. Reasons over the other options: instrumenting once with standard OpenTelemetry spans eliminates vendor lock-in while allowing seamless switching between a fully local open-source Docker UI (Arize Phoenix, keeping trace payloads on-machine) and a dedicated LLM cost/prompt platform (Langfuse, cloud or self-hosted) via environment configuration alone, teaching both industry-standard OpenTelemetry instrumentation and practical self-hosted/LLMOps observability. Emitting only local JSON/OTLP files leaves no out-of-the-box UI for inspecting prompts, latency, and token spend; adopting `LangSmith` would lock tracing to the LangChain ecosystem and require shipping trace data to a proprietary managed service; committing to only Langfuse or only Arize Phoenix would force an unnecessary tradeoff between local privacy and managed convenience when standard OTLP serves both behind one port.

## Considered Options

- **OpenTelemetry SDK + local JSON/OTLP file exporter only:** Zero external account and 100% offline/private, but lacks an out-of-the-box prompt, latency, and cost visualization UI.
- **LangSmith:** Polished managed LLM tracing and evaluation UI, but creates vendor lock-in to the LangChain ecosystem and sends trace payloads off the local machine.
- **Langfuse only (without Arize Phoenix):** Strong LLM prompt/cost dashboard, but requires managing or authenticating to a Langfuse instance even for quick offline local debugging.
- **Arize Phoenix only (without Langfuse):** Fully local open-source OTel UI with zero external accounts, but requires keeping a local Docker container running and leaves out cloud/self-hosted Langfuse support when wanted.

## Consequences

- Base package installs and core domain tests require zero OpenTelemetry packages; `InMemoryTracer` powers offline tests (`test_records_span_with_tokens_latency_and_cost`, `test_redacts_secrets_from_trace_attributes` in #60).
- Switching between Arize Phoenix (local Docker), Langfuse (self-hosted or cloud), or any other OTLP-compatible backend changes only environment variables and zero Python code.
- Pre-export secret redaction is enforced before spans leave the process and verified by automated tests against credential patterns.
- Exporter timeouts or unreachable local collectors fail open with local logging and never impact Phase 1 **Offer** delivery latency.
