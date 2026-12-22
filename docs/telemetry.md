# Offer traces

Tracing is off by default. Install `uirasu[observability]` in the runner's
environment and set one OTLP endpoint before starting `python -m uirasu run`.
The runner uses its own OpenTelemetry provider. With both endpoint variables
empty it loads no SDK and sends nothing, even to localhost. A configured
endpoint without the extra produces a warning and leaves tracing off.

## Reading a trace

The `offer` span covers Phase 1. Its children describe the steps reached
before a rejection, duplicate, failure or successful publication.
A Perk appears as an `offer` span without children.

| Span | Measurement |
| --- | --- |
| `normalize` | Convert the raw Offer to the domain object |
| `classify` | Decide the classification and Niche |
| `publish` | Route and publish, including retries, with `latency_ms` |
| `enrich` | Phase 2 work linked to the original Offer, even after Phase 1 ends |
| `tfidf` | Local prediction inside enrichment, with `confidence` and `latency_ms` |
| `llm` | One provider request, with configured `model`, `latency_ms`, `schema_error` and available usage |

Compute p95 across `latency_ms` for the same operation. A cache hit
(`cache_hit`), insufficient budget (`budget_exhausted`) or a quota pause
(`paused`) marks `enrich`. A skipped request creates no `llm`. The request
that triggered a 429 has a span without a charge. Escalation can produce two
request spans. Embeddings are pending issue #58.

When the provider reports both counts, the adapter records `input_tokens`
and `output_tokens` even if the model output fails validation. With prices
from [enrichment.toml](enrichment.md#routing-and-daily-spend) for the requested
model, the estimate uses Decimal arithmetic before conversion to an OTLP number.

```text
cost_usd = (input_tokens × input rate + output_tokens × output rate) / 1,000,000
```

Missing rates or usage leave cost absent. The budget ledger independently
retains reservations when calls fail. Summing trace estimates can therefore
differ from the ledger.

## Privacy and failure handling

Only the fields above and the exception type name (`error_type`) pass the
attribute filter. Text passes through the log redactor before export.
Use public model identifiers. Keep secrets out of model names. The runner
never adds titles, Post Text, summaries, prompts, responses, URLs, chat or
channel IDs, exception messages or stack traces. The resource contains only
`service.name=uirasu` and `service.version`.

A tracing failure warns once per Offer and delivery continues. Export runs in
the background with room for 1,024 spans and batches of up to 128. A slow
collector can lose spans. Shutdown waits at most 1.5 seconds for the exporter.

## Endpoint examples

Uirasu sends OTLP protobuf over HTTP.
[Phoenix](https://arize.com/docs/phoenix/self-hosting/configuration) accepts
HTTP and gRPC. [Langfuse](https://langfuse.com/integrations/native/opentelemetry)
accepts HTTP and does not support gRPC. Neither connection was tested.
The integration test decodes protobuf at its own loopback HTTP server.

For a local Phoenix instance with its default HTTP port, use the base URL.
The exporter appends `/v1/traces`. Clear any previous exporter credentials
before switching collectors.

```sh
unset OTEL_EXPORTER_OTLP_TRACES_ENDPOINT OTEL_EXPORTER_OTLP_HEADERS OTEL_EXPORTER_OTLP_TRACES_HEADERS
export OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:6006
```

For Langfuse, supply the regional or self-hosted origin, project ID and secret
key through private environment settings. The trace-specific URL takes
precedence and includes the full path. Keep headers out of source control.

```sh
export OTEL_EXPORTER_OTLP_TRACES_ENDPOINT="${LANGFUSE_ORIGIN}/api/public/otel/v1/traces"
export OTEL_EXPORTER_OTLP_TRACES_HEADERS="Authorization=Bearer%20${LANGFUSE_SECRET_KEY},langfuse-project-id=${LANGFUSE_PROJECT_ID},x-langfuse-ingestion-version=4"
```
