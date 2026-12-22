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
