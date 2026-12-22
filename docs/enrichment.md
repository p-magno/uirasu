# Optional Phase 2 enrichment

**Phase 1** routes and publishes the Offer immediately. The Engine records the
Publisher's receipt before queuing any work. Replaying a post with no new
publication makes no request. Concurrent publications of the same post share
one pending job.

**Phase 2** can add one short line to the post. The Engine renders the whole
message again from the stored Offer and alert and calls `Publisher.edit` with
the original publication ID. The proposed Niche and confidence are available
to callers of `AsyncEnricher`. They never change routing or the displayed Niche.
An end signal invalidates pending enrichment and waits for any edit already
underway before marking the post ended. Pending jobs live only in memory.

## Enable Ollama locally

1. Start Ollama with a model that supports JSON output. Check the exact name
   in your local installation.
2. Copy `config/examples/enrichment.toml` to your private configuration
   directory. Set `model` to that name and `enabled = true`. Keep
   `base_url = "http://127.0.0.1:11434/v1"` and `api_key_env = ""`.
3. Start the runner with `python -m uirasu run --config /path/to/config`.
   Remove the file or set `enabled = false` to disable enrichment on restart.

A missing file leaves enrichment off. Invalid settings stop startup. Only the
dedicated gateway can reach the configured loopback scheme, host and port.
It accepts 127.0.0.0/8, ::1 and localhost, refuses redirects and checks
`robots.txt` before posting to `/chat/completions`.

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
line breaks or numeric tokens absent from the title and price. A discarded or
missing summary leaves the publication untouched. These checks cannot verify
every claim in generated prose.

## Failure handling

- The example allows one worker and 64 waiting jobs. A full queue drops new work
  with a warning. The runner drains on normal exit for up to `timeout_seconds`
  plus one second, then cancels unfinished work.
- Missing credentials, network failures, refusals, malformed output and timeouts
  (15 seconds by default) produce warnings without logging response bodies.
  A failed edit is logged separately from Phase 1 delivery.
- HTTP 429 pauses new provider calls for `Retry-After`, or `pause_seconds`
  (60 by default). Workers skip jobs during the pause. There is no retry,
  model change, credential rotation or provider switch.
- A robots.txt refusal blocks enrichment and is logged. Any exception for cloud
  APIs awaits the owner's decision.

Run `uv run pytest -s tests/integration/test_two_phase_enrichment.py` to compare
Phase 1 medians with and without a delayed fake provider.
