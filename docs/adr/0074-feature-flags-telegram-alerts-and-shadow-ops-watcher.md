# 0074. External Feature Flags (PostHog Cloud), Telegram Admin Alerts, and 3A Ops Watcher with 3C Shadow Mode

- **Date:** 2026-12-16
- **Status:** Accepted
- **Decides:** #199
- **Relates to:** ADR 0001, ADR 0023, ADR 0047, ADR 0072

## Context

Under Quality Pipeline Piece 17 (Layered Observability, Option B — decided 2026-12-16), `uirasu` and
`bot-promocoes-fontes` serve as the **Level 2 pilot**. Three observability pillars were already
addressed or decided:

- structured JSON logs with secret redaction (#57 / PR #113);
- OpenTelemetry tracing behind `TelemetryPort` with Langfuse and Arize Phoenix exporters (ADR 0023,
  #60);
- a private FastAPI dashboard over Tailscale (ADR 0047, #144).

Three operational pillars remained undecided before implementation (#200):

1. where feature flags and kill switches live so features (such as coupons, photo previews, or LLM
   enrichment) can be toggled without editing code or redeploying;
2. where operational alerts (recurring errors and abnormal silence) are delivered; and
3. how much authority an operational watcher bot has when anomalies occur.

## Decision

1. **External feature flags behind `FeatureFlagPort` with PostHog Cloud as the first adapter (1C / A):**
   - `uirasu.ports.feature_flags` defines the domain-facing `FeatureFlagPort` protocol
     (`is_enabled(flag, default=True)` and `disable(flag, reason)`) and the explicit set of
     non-destructive kill switches (`SAFE_MITIGATION_FLAGS`: `enable_coupons`,
     `enable_photo_preview`, `enable_llm_enrichment`).
   - `InMemoryFeatureFlags` provides deterministic offline evaluation for unit and integration tests.
   - `PostHogFeatureFlags` connects to **PostHog Cloud** (1M free evaluations/month) using local
     evaluation (`/api/feature_flag/local_evaluation/`) cached in memory so checking a flag during
     offer handling adds zero network latency. On refresh failure or missing credentials, the
     adapter fails safe to the last cached value or the caller's `default`. Disabling a flag via API
     requires explicit `personal_api_key` and `project_id` secrets from the private deployment.
   - PostHog key prefixes (`phc_`, `phx_`) are added to `uirasu.app.log.redact` so credentials never
     appear in structured logs.

2. **Private Telegram admin alerts behind `OpsAlertPort` (2A):**
   - `uirasu.ports.ops_alerts` defines `OpsAlert`, `AlertSeverity`, and `OpsAlertPort`.
   - `TelegramAdminAlerts` sends operational alerts to the operator's private admin chat/channel via
     the Telegram Bot API using the existing bot, redacting secrets before transmission and failing
     open so alerting outages never interrupt offer delivery.

3. **3A Ops Watcher with 3C Shadow Mode (`uirasu.app.ops_watcher`, 3A + shadow evaluation of 3C):**
   - `OpsWatcher` tracks component failures and abnormal silence (default: >30 minutes with no
     ingested activity during the configured daytime active window).
   - **Active authority (3A):** when a component tied to a flag in `SAFE_MITIGATION_FLAGS` hits its
     consecutive error threshold, the watcher disables that safe flag through `FeatureFlagPort` and
     sends a diagnostic alert through `OpsAlertPort`.
   - **Shadow evaluation of broad actions (3C shadow mode):** when a severe condition would require
     a broad 3C intervention (such as pausing a publisher, disabling a non-safe flag, or restarting
     a service), the watcher **does not execute it**. Instead, it records a `ShadowAction` in
     `ShadowActionStore` and emits an alert tagged `[SIMULAÇÃO 3C]` with the action ID and reason.
     The operator later classifies recorded shadow actions as true positive or false positive to
     measure the real false-positive rate before deciding whether to promote any 3C action.

**User rationale:** using PostHog Cloud behind `FeatureFlagPort` avoids running extra local flag
infrastructure on the home PC while keeping a generous free tier that also scales to web apps like
Gradear; Telegram admin alerts reuse the channel already checked on mobile at zero cost; limiting
autonomous actions to safe kill switches (3A) protects the live channels from false positives while
shadow-logging 3C recommendations gathers real data to evaluate whether broader autonomy is safe.

## Considered Options

### Feature flag backend
- **Local `flags.toml` file (1A):** zero external account, but requires editing a file on the PC to
  toggle a flag from mobile.
- **SQLite flags table (1B):** tied to the private dashboard (#144) being live first.
- **Unleash Open Source (1C / B):** strong enterprise pattern, but requires maintaining Unleash and
  PostgreSQL containers on Windows.
- **Flagsmith (1C / C):** smaller cloud free tier (50k req/month) and 1-project self-hosted limit.
- **Flipt v2 (1C / D):** lightweight GitOps server in Go, but still requires local service
  management on the PC.
- **GrowthBook (1C / E):** focused on statistical A/B experimentation and requires MongoDB when
  self-hosted.
- **PostHog Cloud behind `FeatureFlagPort` (1C / A, chosen):** zero local server overhead, 1M free
  evaluations/month, local evaluation in Python, reusable across Python and Next.js projects, and
  isolated behind a port so switching providers later requires no domain changes.

### Alert channel
- **Private Telegram admin chat/channel (2A, chosen):** instant mobile delivery using existing bot
  infrastructure at zero extra cost.
- **Mesa push + Telegram (2B):** duplicates alert routing before the pilot proves signal quality.
- **E-mail / generic webhook (2C):** slower response for live deal-channel outages.

### Ops watcher authority
- **Read-only diagnostics (3B):** zero risk of wrong action, but leaves broken non-critical extras
  failing until manual intervention.
- **Broad autonomy now (3C):** can restart services or pause publishers automatically, but carries
  unmeasured false-positive outage risk.
- **3A safe kill switches + 3C shadow mode (chosen):** immediately contains non-destructive failures
  while measuring the true false-positive rate of 3C decisions on real production traffic.

## Consequences

- `Engine` accepts an optional `feature_flags: FeatureFlagPort | None = None` (default `None`
  preserves full backwards compatibility; when present, `enable_coupons` can disable coupon handling
  without redeploying).
- `runner.run_once` accepts an optional `watcher: OpsWatcher | None = None` to report activity and
  publish failures without coupling the runner to Telegram or PostHog.
- No new third-party runtime dependency is added to `pyproject.toml`: `PostHogFeatureFlags` and
  `TelegramAdminAlerts` use `aiohttp` (already a core dependency) with injectable HTTP transports
  for offline tests.
- Promoting any action from 3C shadow mode to active execution requires a separate decision backed
  by the measured `false_positive_rate` from `ShadowActionStore`.
