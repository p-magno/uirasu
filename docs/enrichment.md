# Optional Phase 2 enrichment

**Phase 1** routes and publishes the Offer immediately. The Engine records the
Publisher's receipt before queuing any work. Only the first round of public
publications of a post queues a job. A replay, or a later publication such as a
Great Deal confirmed by comments, makes no request and goes out without the
summary.

**Phase 2** can add one short line to the post. The Engine renders the whole
message again from the stored Offer and alert and calls `Publisher.edit` with
the original publication ID. The proposed Niche and confidence are available
to callers of `AsyncEnricher`. They never change routing or the displayed Niche.
An end signal invalidates pending enrichment and waits for any edit already
underway before marking the post ended. A post that ends while its first
publication is still going out is never enriched. Pending jobs and the most
recent ended posts live only in memory.

Each edit sends the whole message
([ADR 0036](adr/0036-phase-2-edit-sends-the-whole-message.md)), so the summary
replaces details an earlier `add_details` call added without `ended`.

## Enable Ollama locally

1. Start Ollama with a model that supports JSON output. Check the exact name
   in your local installation.
2. Copy `config/examples/enrichment.toml` to your private configuration
   directory. Set `model` to that name and `enabled = true`. Keep
   `base_url = "http://127.0.0.1:11434/v1"` and `key_env = ""`.
3. Start the runner with `python -m uirasu run --config /path/to/config`.
   Remove the file or set `enabled = false` to disable enrichment on restart.

A missing file leaves enrichment off. Invalid settings stop startup. Only the
dedicated gateway can reach the configured loopback scheme, host and port.
It accepts 127.0.0.0/8, ::1 and localhost and refuses redirects.

## What the provider receives

For a remote provider, set its HTTPS base URL, model and the **name** of the
environment variable holding the key. Keep the key outside TOML. The provider
receives the model name, instructions, JSON schema and a JSON object containing
the title, price with currency, store and configured Niche IDs. No Source field,
post ID, product URL or coupon field is sent. Review what your Sources put in
titles and store names before enabling remote processing. Local Ollama keeps
these requests on loopback.

The system instruction treats the quoted title as untrusted data. The adapter
caps responses at 64 KiB and validates the model's JSON, refusing extra fields
and invalid confidence values. Unknown Niches become null. It discards summaries
over 200 characters or containing links, mentions, coupon text, control characters,
line breaks or numbers the Offer does not support. A number passes only when the
title has the same number written the same way, or when it is worth exactly the
price read in the Offer's market format. For `pt-BR` that means `1.999,90`, and
for `en-US` `1,999.90`. A hyphen before a number is not a sign, so `RTX-4060`
and `RTX 4060` match. A discarded or missing summary leaves the publication
untouched. These checks cannot verify every claim in generated prose.

## Failure handling

- The example allows one worker and 64 waiting jobs. A full queue drops new work
  with a warning. The runner drains on normal exit for up to `timeout_seconds`
  plus one second, then cancels unfinished work. Any exit that drops work,
  an exception included, logs how many queued offers were dropped and how many
  in progress were cancelled.
- Missing credentials, network failures, refusals, malformed output and timeouts
  (15 seconds by default) produce warnings without logging response bodies.
  A failed edit is logged separately from Phase 1 delivery.
- HTTP 429, or 503 with `Retry-After`, pauses new provider calls for that time.
  Without a usable value, or when it is zero or a past date, the pause is
  `pause_seconds` (60 by default). Calls in progress on other workers are
  cancelled and dropped, even one still waiting for its turn in the gateway.
  Edits already started finish. Workers skip jobs during the pause. There is no
  retry, model change, credential rotation or provider switch.
- `robots.txt` speaks to robots that read websites, so the gateway does not read
  it for requests to the configured `base_url`. A redirect is never exempt, and
  the rest of the gateway still applies
  ([ADR 0103](adr/0103-robots-txt-does-not-govern-the-configured-llm-api.md)).

Run `uv run pytest -s tests/integration/test_two_phase_enrichment.py` to compare
Phase 1 medians with and without a delayed fake provider.

## Routing and daily spend

The optional tables in `config/examples/enrichment.toml` follow ADR 0021.
During a quota pause the router rejects every request. Otherwise it checks
the Product Key and Market cache first. Entries expire after `ttl_seconds`
(default 3600). A hit checks the current Niche list and validates the summary
against the current title, coupon and price again. Rejected fields disappear
without another request. A different store can reuse the Niche, but a summary
naming the original store is dropped. Writes remove expired entries. Concurrent duplicates share a successful result.

Set `routing.local_path` to an absolute path or a path relative to the configuration
directory for a trained Niche classifier with the `ml` extra. A configured but unavailable classifier logs
one warning at startup. A known label with confidence at least
`local_threshold` (0.9) returns immediately without a summary or token usage.
Otherwise the router calls `model`. Only missing confidence or a value below
`escalation_threshold` (0.7) allows one call to `routing.strong` on the same
endpoint. A normal failure or insufficient budget for that call keeps the
first result. The dispatcher applies `timeout_seconds` to the entire offer,
so a slow strong model can cost the first result too. A quota response at either stage pauses the round.

Loopback needs no prices with the default zero budget. Remote operation
requires a positive `budget.daily_usd`. For any positive budget, pass
`--database` and configure `[prices."model-name"]` for each model. The operator
must update the quoted USD rates per million input and output tokens when
the provider changes them. Keep the same SQLite file across restarts.

Before each call SQLite records a reservation against the UTC day of dispatch.
For example, a 2,000-byte JSON body at USD 1 per million input tokens and
256 output tokens at USD 3 per million reserve USD 0.002768. With USD 0.002
left, the router skips that call and warns once per day. Phase 1 continues.
The bound assumes the provider bills at most one input token per serialized
byte including chat overhead and honors `routing.max_output` (sent as `max_tokens`). Verify those assumptions
before using a paid endpoint. Reported usage of 800 input and 100 output
tokens reduces the charge to USD 0.0011. Missing usage, errors, timeouts and
cancellations retain the full reservation. If usage exceeds the reservation,
the full reported cost counts even above the cap. The balance includes open
reservations and blocks new calls until another reservation fits.

In the invented `test_synthetic` workload, two products appear three times
each. One clears the local threshold and neither needs escalation. Six calls
without either optimization fall to three with classification alone, two
with caching alone and one with both.
