# Egress HTTP Gateway

Every request Uirasu makes to read a website goes through one module, the **Egress HTTP Gateway**
(`src/uirasu/gateway/`). That covers polling a public feed and following a link (often a shortener)
to its **Canonical URL**. The gateway is the legitimate egress path chosen in
[ADR 0003](adr/0003-permitted-sources-and-legitimate-egress-gateway.md), built on `aiohttp` and
`protego` ([ADR 0015](adr/0015-aiohttp-and-protego-for-the-egress-gateway.md)). It never works
around a block: a `403`, an anti-bot page or a CAPTCHA comes back to the caller as it came.

An official API called with the owner's own credentials is not "reading a website". `robots.txt`
does not govern it, and the Telegram Publisher calls the Telegram Bot API directly, with its own
pacing ([ADR 0062](adr/0062-robots-txt-governs-reading-websites-not-official-apis.md)). The
optional LLM API does go through a gateway instance of its own, which skips only the `robots.txt`
check for that address
([ADR 0103](adr/0103-robots-txt-does-not-govern-the-configured-llm-api.md)).

This page covers the gateway's architecture, the guarantees it enforces, the metrics it records,
and how to watch its traffic with a local `mitmproxy` while developing.

## Architecture

The core depends only on two ports in `src/uirasu/ports/http_client.py`. The gateway package
provides their adapters.

| Port | Adapter | What it does |
| --- | --- | --- |
| `HttpClient` | `EgressHttpGateway` (`gateway/client.py`) | Sends one request through every guard and returns an `HttpResponse` with the final URL, the redirect chain and the latency |
| `UrlResolver` | `EgressUrlResolver` (`gateway/client.py`) | Follows a link through the same gateway until it reaches a store's product page, and returns its `CanonicalUrl` |

The guards live in their own modules. Each is small and testable without a network:

| Module | Guard |
| --- | --- |
| `gateway/ssrf.py` | URL and address checks (`check_url`, `check_resolved`) and the redirect hop policy (`RedirectPolicy`) |
| `gateway/robots.py` | `robots.txt` per origin (`RobotsGuard`, RFC 9309) |
| `gateway/rate_limit.py` | Per-domain pacing and `Retry-After` handling (`RateLimiter`, `retry_after`) |
| `gateway/cache.py` | `ETag` / `If-None-Match` conditional cache (`HttpCache`, RFC 9111) |
| `gateway/metrics.py` | One structured record per request (`GatewayMetrics`, `RequestRecord`) |
| `gateway/client.py` | The composition: `EgressHttpGateway`, `EgressUrlResolver`, and `SsrfSafeResolver`, the DNS resolver that refuses internal addresses |

### The path of one request

The gateway follows redirects itself, so every hop of a chain goes through the same steps:

```text
caller ──► fetch(HttpRequest)
             │
             ▼  for the request URL and then for every redirect hop
           1. SSRF check of the URL ............ check_url
           2. robots.txt for the hop's origin .. RobotsGuard  (fetched through steps 1, 3, 4, 5
                                                               and the redirect check)
           3. per-domain rate limit ............ RateLimiter  (wait for the slot, or refuse)
           4. conditional headers .............. HttpCache    (If-None-Match on GET)
           5. the request, redirects off ....... aiohttp + SsrfSafeResolver (DNS checked)
                │
                ├─ 301/302/303/307/308 ─► RedirectPolicy checks the Location ─► back to 1
                ├─ 429/503 + Retry-After ─► block the domain, retry (at most max_retries)
                └─ anything else ─► HttpCache answers a 304 from its copy ─► HttpResponse
             │
             ▼
           6. metrics: one RequestRecord for the whole fetch
```

The SSRF check comes before `robots.txt` on purpose, so the gateway never fetches a `robots.txt`
from an internal host.

## Guarantees

### SSRF: only public hosts

- A URL is checked before every hop. Only `http` and `https` are accepted, the host is
  IDNA-normalized, and anything parsers disagree on is refused rather than interpreted:
  credentials in the URL, backslashes, spaces, control characters, percent-encoded hosts, legacy
  IPv4 spellings (`2130706433`, `0x7f.1`, `127.1`), single-label names such as `intranet`, and
  `localhost` names.
- An address is allowed only when it is globally routable unicast. Private, loopback,
  link-local, CGNAT (`100.64.0.0/10`), multicast, reserved and documentation ranges are refused,
  and so is every IPv6 form that embeds a non-public IPv4 address (IPv4-mapped, NAT64, 6to4,
  Teredo).
- Every name is resolved by `SsrfSafeResolver` before connecting, and **every** address it returns
  must be public. The connection goes only to those addresses, so DNS cannot point a public name
  at an internal host between the check and the connection.
- A refused URL or hop raises `SsrfViolationError`, carrying the URL that was refused.

### robots.txt (RFC 9309)

- Rules are fetched once per origin (scheme, host, port), matched against the product token
  `Uirasu`, and cached for 24 hours. Only the first 500 KiB are parsed, the minimum the RFC asks
  crawlers to read.
- A `4xx` answer means "unavailable", so everything is allowed. A `429`, a `5xx`, or a redirect
  chain that is too long or loops means "unreachable", so everything is disallowed. That verdict is
  cached for only 10 minutes, so the guard tries again soon.
- A disallowed path raises `RobotsDisallowedError`. `/robots.txt` itself is always allowed.
- The `robots.txt` request goes through the same SSRF checks, rate limit and redirect policy as
  any other request.
- One exception, off by default: a gateway built with `api_base_url` does not read `robots.txt` for
  a request that starts under that base URL. The scheme, host and port must match exactly and the
  path is compared by whole segments. Dot segments, escapes and empty segments are not covered.
  The base must be HTTPS or the allowed loopback origin. Redirect hops are always checked, and
  every other guard still applies. Only the runner sets it, for the LLM of `enrichment.toml`
  ([ADR 0103](adr/0103-robots-txt-does-not-govern-the-configured-llm-api.md)).

### Rate limits and Retry-After

- Requests are paced per domain, by default at one request per second with no burst
  (`rate_per_second=1.0`, `burst=1`). Concurrent callers each reserve their own slot.
- If the wait for a slot would be longer than `max_wait_seconds` (60 s by default), the gateway
  raises `RateLimitExhaustedError` instead of waiting.
- A `429` or `503` with a usable `Retry-After` header (seconds or an HTTP date) blocks the domain
  until that time. The request is retried at most `max_retries` times (2 by default), then the
  gateway raises `RateLimitExhaustedError`.
- **No other status is ever retried**, `403` included. A block or a CAPTCHA is returned to the
  caller, and the source can then be dropped
  ([ADR 0003](adr/0003-permitted-sources-and-legitimate-egress-gateway.md)).

### Redirects and headers

- At most 5 hops are followed (`RedirectPolicy.max_hops`). A longer chain or a loop raises
  `RedirectLimitError`.
- A `303`, or a `301`/`302` after a `POST`, continues as a `GET` without a body. A `HEAD` stays a
  `HEAD`.
- When a redirect leaves the origin, only `Accept` and `Accept-Language` (and `Content-Type` if the
  body is kept) go along. Credentials and API keys never reach another site.
- Every request carries the gateway's own `User-Agent`
  (`Uirasu/<version> (+https://github.com/p-magno/uirasu)`), and callers cannot replace it. A
  caller's `Host` header is never sent, and cookies are never stored.

### ETag cache

- Only plain `GET`s are cached, in memory: by default at most 1000 entries and 32 MiB, least
  recently used out first. A stored `ETag` is sent as `If-None-Match`, and a `304 Not Modified` is
  answered from the stored copy.
- `HEAD` requests, requests with `Authorization`, and responses with `Vary` or
  `Cache-Control: no-store` are never stored.

### Time and size limits

- `HttpRequest.timeout_seconds` (10 s by default, at most 120 s) covers the whole fetch:
  redirects, rate-limit waits and `robots.txt` fetches included. A timeout raises
  `TransportError`.
- A body larger than `HttpRequest.max_body_bytes` (5 MiB by default) raises
  `ResponseTooLargeError`.

### Typed errors

A non-2xx status is not an error: it comes back as an `HttpResponse` with `ok == False`. The
gateway raises only these errors, so callers can tell a refusal from a network failure:

| Error | When |
| --- | --- |
| `SsrfViolationError` | The URL, a redirect hop, or a resolved address is not public |
| `RobotsDisallowedError` | `robots.txt` forbids the path, or the site's `robots.txt` is unreachable |
| `RateLimitExhaustedError` | The per-domain wait is too long, or the server keeps asking to wait |
| `RedirectLimitError` | The chain is longer than the allowed hops, or loops |
| `ResponseTooLargeError` | The body is larger than `max_body_bytes` |
| `TransportError` | The network failed: timeout, DNS, TLS, refused connection |
| `UnresolvedLinkError` | `EgressUrlResolver` did not reach a store's page |

### Link resolution

`EgressUrlResolver` turns a link into the `CanonicalUrl` of its destination:

1. A link that already is a store's product link is parsed without any request. So is one wrapped
   by a known affiliate redirect (Awin `cread.php?ued=…`, Rakuten LinkSynergy `deeplink?murl=…`),
   whose own `robots.txt` disallows automated visits
   ([ADR 0067](adr/0067-fashion-retailers-and-affiliate-redirect-unwrapping.md)).
2. Otherwise it sends a `HEAD`, and a `GET` when the `HEAD` arrives nowhere (some shorteners answer
   `HEAD` with `404`).
3. It stops at the first redirect whose `Location` is a store's product link. That link is read
   from the header and **never requested**, so the store's page and its `robots.txt` are not
   visited ([ADR 0065](adr/0065-resolver-reads-the-store-link-without-visiting-it.md)).
4. Anything else, such as a shortener that answers `200` and redirects with JavaScript, raises
   `UnresolvedLinkError`. The resolver never hands back a link that may carry another affiliate's
   id.

## Observability metrics

`GatewayMetrics` (`gateway/metrics.py`) receives one `RequestRecord` per `fetch` call. Redirect
hops, `Retry-After` retries and the `robots.txt` fetch belong to that one record; they are not
counted separately.

| Field | Meaning |
| --- | --- |
| `domain` | Host of the request URL |
| `method` | HTTP method |
| `status` | Last HTTP status received, or `None` if no answer arrived |
| `latency_ms` | Time for the whole fetch, waits and redirects included |
| `from_cache` | `True` when a `304` was answered from the cache |
| `redirects` | Number of redirects followed |
| `outcome` | `ok`, `http_error` (a non-2xx answer the gateway did not stop on purpose), or the name of the error raised, such as `RobotsDisallowedError`. When a `stop_before` check ends the chain at a store redirect, the outcome is `ok` even though `status` is a 3xx |

Records hold no URL path and no query string, so tokens in URLs never reach a log.

`GatewayMetrics` keeps:

- the most recent `max_records` records (1000 by default), in `metrics.records`;
- running totals since start (requests, cache hits, outcomes) and per-domain counters of requests,
  outcomes and status codes. At most `max_domains` domains (256 by default) are counted by name.
  Later ones share the `(other)` bucket, so links to arbitrary hosts cannot grow memory without
  limit;
- an optional `sink` that receives each record as it is made (a logger, for example). A sink that
  fails never hides the request's own result: the failure is counted in `sink_errors` and kept in
  `last_sink_error`.

`metrics.snapshot()` returns the totals and the nearest-rank p50 and p95 latency over the recent
records. This is the snapshot after one `GET https://example.org/` (latency rounded):

```json
{
  "requests": 1,
  "cache_hits": 0,
  "sink_errors": 0,
  "outcomes": { "ok": 1 },
  "domains": {
    "example.org": {
      "requests": 1,
      "outcomes": { "ok": 1 },
      "statuses": { "200": 1 }
    }
  },
  "latency_ms_p50": 1043.6,
  "latency_ms_p95": 1043.6
}
```

The per-domain counters show which source starts answering `403` or `429`, so it can be dropped
instead of worked around.

!!! note "Where the metrics go today"
    The metrics live in memory, on `gateway.metrics`. The RSS source builds its gateway without a
    sink, so nothing is exported yet. Sending records to the telemetry port is planned with
    [ADR 0023](adr/0023-opentelemetry-telemetry-port-with-langfuse-and-phoenix-exporters.md).

### Reading the metrics in development

This script sends one request through a gateway with the same identity as the RSS source, then
prints the record, the response and the snapshot. Save it **outside** the repository, for example
as `/tmp/egress_probe.py`:

```python
"""Fetch one public page through the Egress HTTP Gateway and print what it measured."""

import asyncio
import json
import sys

from uirasu.gateway.client import EgressHttpGateway
from uirasu.gateway.metrics import GatewayMetrics
from uirasu.ports.http_client import HttpRequest
from uirasu.sources.rss_feed import ROBOTS_AGENT, USER_AGENT


async def main(url: str) -> None:
    metrics = GatewayMetrics(sink=print)  # one RequestRecord per fetch
    async with EgressHttpGateway(
        user_agent=USER_AGENT, product_token=ROBOTS_AGENT, metrics=metrics
    ) as gateway:
        response = await gateway.fetch(HttpRequest(url=url))
        print(response.status, response.final_url, response.redirects)
    print(json.dumps(metrics.snapshot(), indent=2))


asyncio.run(main(sys.argv[1]))
```

```sh
uv run python /tmp/egress_probe.py https://example.org/
```

Point it only at pages you are allowed to read, such as `example.org`. Every run is a real request
to a third-party site.

## Inspecting traffic with a local mitmproxy

[ADR 0003](adr/0003-permitted-sources-and-legitimate-egress-gateway.md) chose
[mitmproxy](https://mitmproxy.org/) to inspect HTTP/TLS headers, redirect chains and real
responses **during development**. It shows what the metrics leave out: every hop as its own flow,
the `robots.txt` requests, the exact headers sent and received, and the TLS details of each
connection.

!!! warning "Development machine only"
    mitmproxy is never part of the engine. It is not a project dependency and never runs on a
    server. Do not add it to `pyproject.toml`.

### Why local capture mode

The gateway builds its own `aiohttp` session and does not read `HTTP_PROXY` or `HTTPS_PROXY`
(the gateway does not turn on `aiohttp`'s `trust_env`, which is off by default). Pointing those variables at mitmproxy changes nothing. Use
mitmproxy's **local capture mode** instead. It intercepts the connections of a chosen process at
the operating-system level, with no change to Uirasu's code or configuration.

All guards keep working. The process still resolves every name through `SsrfSafeResolver` and
connects only to the public addresses it checked; mitmproxy takes the connection after that.

Local capture is available on macOS, Linux and Windows, with platform limits:

- **macOS:** the first run asks you to allow mitmproxy's network extension in System Settings.
- **Linux:** it needs `sudo` (to load an eBPF program) and kernel 6.8 or newer. Containers are
  captured only on the host network (`docker run --network host`). WSL is not supported.

See [mitmproxy's modes](https://docs.mitmproxy.org/stable/concepts/modes/#local-capture) for
details.

### Step by step

1. **Install mitmproxy outside the project**, for example with `uv tool install mitmproxy`,
   `pipx install mitmproxy`, or `brew install --cask mitmproxy`.
2. **Start it once to create its certificate authority** (for example, run `mitmdump` and stop it
   with `Ctrl+C`). The first start writes
   `~/.mitmproxy/mitmproxy-ca-cert.pem` (public certificate) and `~/.mitmproxy/mitmproxy-ca.pem`
   (with the **private key**).
3. **Make a trust bundle for one process, outside the repository.** `aiohttp` trusts Python's
   default CA file, which the `SSL_CERT_FILE` variable replaces. Join that file with mitmproxy's
   certificate:

    ```sh
    default_ca="$(uv run python -c 'import ssl; print(ssl.get_default_verify_paths().openssl_cafile)')"
    bundle="$(mktemp -d)/uirasu-mitm-bundle.pem"
    cat "$default_ca" ~/.mitmproxy/mitmproxy-ca-cert.pem > "$bundle"
    ```

    If `default_ca` names a file that does not exist, use your system's CA bundle instead.
    Do not install mitmproxy's certificate in the system keychain or trust store for this.

4. **Start the capture for Python processes only**, with the web interface or in the terminal:

    ```sh
    mitmweb --mode local:python                     # flows in the browser
    mitmdump --mode local:python --set flow_detail=2  # URL, status and headers in the terminal
    ```

    `local:python` matches every process whose name contains `python`. To capture a single
    process, use its PID instead (`--mode local:12345`).

5. **Run the code you want to inspect with the bundle**, in another terminal:

    ```sh
    SSL_CERT_FILE="$bundle" uv run python /tmp/egress_probe.py https://example.org/
    ```

6. **Stop mitmproxy** (`Ctrl+C`) when you are done, and delete the bundle.

### What to look for

- **`robots.txt` first.** The first request to an origin is preceded by
  `GET /robots.txt`. Later requests reuse the cached rules for 24 hours.
- **One flow per hop.** The gateway turns off automatic redirects, so each `301`/`302`/`303`/
  `307`/`308` and its `Location` appear as a separate flow, each with its own `robots.txt` check
  and rate-limit wait.
- **The last store link does not appear.** When a chain reaches a store's product link,
  `EgressUrlResolver` reads it from the `Location` header and stops. That link is never requested
  ([ADR 0065](adr/0065-resolver-reads-the-store-link-without-visiting-it.md)).
- **`HEAD`, then `GET`.** For a shortener that answers `HEAD` with an error, the same chain appears
  a second time as `GET`.
- **Headers that leave the origin.** After a cross-origin hop, only `Accept` and
  `Accept-Language` (and `Content-Type` with a kept body) are sent. `Authorization` and API keys
  must not appear on another host.
- **The identity.** Every request carries `User-Agent: Uirasu/<version> (+https://github.com/p-magno/uirasu)`.
- **The cache.** A repeated `GET` carries `If-None-Match`, and a `304` answer is served from the
  cache (`from_cache=True` in its record).
- **Pacing.** Requests to the same domain are at least one second apart by default. A `429` or
  `503` is followed by a wait that matches its `Retry-After`.
- **TLS.** Each flow's connection details show the TLS version, the server name (SNI) and the
  server's certificate.

### Rules while capturing

- **Inspect, never change.** Do not use mitmproxy to edit, replay, or forge requests to
  third-party sites. A request replayed or edited in mitmproxy skips the gateway's `robots.txt`,
  rate-limit and SSRF checks, and making traffic look like a browser is exactly what ADR 0003
  forbids.
- **Flows hold secrets.** Captured flows contain `Authorization` headers, API keys and affiliate
  ids. Do not save them (`-w`, `save_stream_file`, HAR export) inside the repository. Delete any
  saved flows when you are done.
- **Keep the CA private.** `~/.mitmproxy/mitmproxy-ca.pem` holds the private key of a CA your
  machine trusted for one process. Never commit or share it.
- **Nothing private in public places.** In issues, PRs and these docs, use placeholders such as
  `example.org`. Never paste real channel names, private feed URLs, tokens or captured flows
  ([ADR 0001](adr/0001-public-private-boundary-and-entry-points.md)).

### Troubleshooting

| Symptom | Likely cause |
| --- | --- |
| `TransportError: ClientConnectorCertificateError … CERTIFICATE_VERIFY_FAILED` | The process runs without `SSL_CERT_FILE`, or the bundle lacks mitmproxy's certificate |
| No flows appear | The process name does not match the capture spec: use its PID. On Linux, check `sudo` and the kernel version, and use the host network in containers |
| `GET /robots.txt` appears only once per origin | Expected: the rules are cached per origin for 24 hours |
| The request never appears, and the caller gets `SsrfViolationError` | Expected: the gateway refused the URL or its address before connecting |
