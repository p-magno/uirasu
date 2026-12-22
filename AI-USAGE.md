# AI Usage & Human Oversight

This document transparently records how AI coding assistants are used in
**Uirasu** and where human ownership and review apply.

## Working Model

I use AI coding assistants as implementation and drafting accelerators, while
retaining full ownership of architecture, domain rules, and every merge to
`main`:

- **Architectural decisions are mine:** Before adopting any library, framework,
  external API, data format, storage/migration strategy, security boundary, or
  testing tool, I evaluate the viable alternatives, make the decision, and
  record my rationale in an Architecture Decision Record (`docs/adr/NNNN-*.md`).
- **AI drafts and implements:** AI assistants help draft specifications,
  documentation, ADRs (based on my recorded decisions), tests, and code in
  small, issue-scoped pull requests.
- **Human review gates every PR:** I review every pull request — checking
  domain correctness, architectural conformance, hygiene, and test evidence —
  before squash-merging into `main`.
- **No AI attribution in git authorship:** Commits reflect my authorship and
  responsibility as repository owner; AI assistance is documented transparently
  here rather than through synthetic commit co-author trailers.

## Division of Responsibilities

| Activity | Primary Role | Oversight / Verification |
| --- | --- | --- |
| Architectural & library decisions | Repository owner | Recorded in `docs/adr/0001`–`0024` (and future ADRs) |
| Domain vocabulary & business invariants | Repository owner | Anchored in [`GLOSSARY.md`](GLOSSARY.md) |
| Specifications, plans, tasks & docs drafting | AI-assisted | Reviewed and approved by repository owner |
| Tests & implementation code (upcoming in `v0.1.0+`) | AI-assisted | Automated quality gates + owner PR review |
| Compliance boundaries (licensing, zero secrets, permitted sources) | Repository owner | Enforced by policy, ADRs, and PR checks |
| Pull request approval & merge to `main` | Repository owner | Manual review + squash merge |

## Verification Standards

AI-drafted code is never trusted on face value. As the `v0.1.0` quality
pipeline rolls out, every code pull request must pass deterministic checks:

- Static linting and formatting (`Ruff`)
- Unit, integration, contract, and property-based tests (`pytest`, `Hypothesis`)
- Line/branch coverage reporting (`coverage.py`) and static analysis
  (`SonarQube Cloud`)
- Dependency vulnerability auditing (`pip-audit`, `Dependabot`)
- Mutation testing (`mutmut`, floor >= 70% domain / >= 50% non-domain) and
  hand-crafted sabotage tests on critical domain invariants

## Local Agent Configuration Boundary

Per [ADR 0001](docs/adr/0001-public-private-boundary-and-entry-points.md),
personal local agent instruction files (`AGENTS.md`, `CLAUDE.md`, `.agents/`)
are kept outside git tracking via `.git/info/exclude` and are never committed
to this repository. This keeps local machine paths and personal workflow
settings out of the public history while keeping transparency centralized in
this file.

## AI Assistance Log

All dates reflect real creation dates (no backdated entries).

| Date | Scope | AI Role | Owner Role |
| --- | --- | --- | --- |
| 2026-12-18 | Offer Outbox review fix (#149, PR `#239`): the Formatter leaves a store id over 1000 characters out of `AlertFacts`, as for sub-unit amounts; unit, source-pass integration, property and sabotage tests; PR description numbers checked | Claude reproduced the reviewed regression on `0033ef4` against `main` and fixed it in the Formatter without changing ADR `0091` or the port | Asked for the review, reviews and merges the PR |
| 2026-12-18 | Offer Outbox review fix (#149, PR `#239`): the Formatter leaves amounts below one minor unit out of `AlertFacts`, so a R$ 0,005 Offer no longer stops the source pass; unit, source-pass integration, property and sabotage tests | Claude reproduced the reviewed regression on `8ef4c17` against `main`, fixed it in the Formatter without changing ADR `0091` or the port, and assessed composing the facts per Destination | Asked for the review, reviews and merges the PR |
| 2026-12-18 | Offer Outbox review fixes (#149, PR `#239`): one-step read and write per revision in a worker thread, refusal after a cut line, publication id checked before writing, one-minor-unit floor for alert facts, `/state/` ignored, runner integration test and Docker CI check of the installed plugin | Claude reproduced each review finding on `e28ceb7`, fixed it, wrote regression tests that fail on the previous code and sabotage cases | Asked for the review, reviews and merges the PR |
| 2026-12-18 | Offer Outbox Publisher (#149): `AlertFacts` on `AlertMessage`, Formatter facts, `offer_outbox` Publisher, JSON Schema v1, integration, property and sabotage tests, ADR `0091`, sample configuration | Claude read ADR `0054` and the video project's matching ADR, presented the five open contract questions with alternatives, implemented the owner's choices and wrote the tests that validate every line against the schema file | Decided the facts field, no image in v1, revisions on edit, `jsonschema` for tests only and the file locations; reviews and merges the PR |
| 2026-12-18 | Shopee affiliate landing `/opaanlp/` (#234): issue, `domain/url.py`, unit, integration, property and sabotage tests, CHANGELOG | Claude (Opus) diagnosed the skipped posts from the production logs, drafted the issue, the fix and the tests. Codex reviewed the changes, anonymized fixtures, reproduced the shortener regression and excluded the Shopee shortener from product detection | Asked for the fix within ADR 0065, reviews and merges the PR |
| 2026-12-18 | Storefront Worker and Tracked Links (#140): `worker/` scaffold, D1 migration, redirect route, Vitest and sabotage tests on Miniflare, StrykerJS, CI and SonarQube scope, ADR `0090`, privacy note | Implemented the issue from ADRs `0045`, `0055`, `0057` and `0060`; presented the options for the code format, the click fields and the redirect allowlist, and proposed a click retention period | Chose the random 8-character code, the minimal click fields without IP, the in-code allowlist and the 395-day click retention, reviews and merges the PR |
| 2026-12-18 | Perk classification and routing (#139): TOML perk rules, `Perk` delivery, routing, message, tests and sabotage case | Codex drafted the domain type, TOML examples, delivery, tests and documentation; Claude reviewed it against ADRs `0051`, `0053` and `0058`, completed it and opened the PR | Chose ADRs `0051`, `0053` and `0058`, reviews and merges the PR |
| 2026-12-18 | Offer Score (#145): `domain/offer_score.py`, `config/scoring.py`, example `scoring.toml`, unit, property and sabotage tests, mutation run, README, CHANGELOG | Codex drafted a first version; Claude (Opus) rewrote it to follow ADR 0059 (fixed scales, missing criteria renormalized), wrote the tests and ran mutmut on the module | Decided ADR 0048 and ADR 0059, reviews the PR |
| 2026-12-09 | Domain glossary (`GLOSSARY.md`), ADRs `0001–0010`, and Spec Kit specs/plans/tasks for `v0.1.0–v0.4.0` | Structured drafting from design sessions | Defined domain boundaries, decided ADRs `0001–0010`, reviewed and committed |
| 2026-12-10 | ADRs `0011–0024` across all milestones (`v0.1.0–v0.4.0`) | Researched options and drafted ADR documents and plan updates | Chose every option, supplied explicit rationales, reviewed and merged PRs `#63`, `#68`, `#71`, `#73`, `#74`, `#75` |
| 2026-12-10 | Repository governance & transparency files (`LICENSE`, `SECURITY.md`, `AI-USAGE.md`, `CHANGELOG.md`, `README.md`) | Drafted governance docs from ADRs and specs | Reviewed against ADRs `0001`, `0002`, `0009`, `0010` and approved PR |
| 2026-12-12 | Per-domain counters in the gateway metrics (#108): issue, tests first, implementation, CHANGELOG | Proposed the idea while comparing the gateway with another egress design, then drafted the issue, tests, and code | Asked to apply only the ideas pertinent to the project, reviews and merges the PR |
| 2026-12-12 | Review of PRs `#103`–`#117` and the restart fix (#118): issue, tests first, migration `0002`, ADR `0038`, CHANGELOG | Reviewed the merged code in place of the unavailable second-opinion model, reproduced the lost-state bug with a test, drafted the fix | Chose to store the post state in the database, reviews and merges the PR |
| 2026-12-12 | RSS/Atom feed Source (#49): ADRs `0039–0041`, tests first, parser, `feeds.toml` loader, Source, sabotage cases, CHANGELOG | Presented the options for XML parsing, the feed configuration, and the price rule, then drafted the ADRs, tests, and code | Chose the standard library without DTDs, the plugin's own `feeds.toml`, and the one-price rule (to study skipped titles before writing per-feed rules), reviews and merges the PR |
| 2026-12-12 | `v0.4.0` distribution in Brazil: ADRs `0042–0050` and six glossary terms (Storefront, Tracked Link, Attribution Tag, Offer Score, Offer Card, Source Provenance) | Researched WhatsApp, link-generation, hosting, attribution and image options, presented them, and drafted the ADRs | Chose every option (release slot, affiliate programs, Telegram sources and provenance, Worker + D1, attribution, dashboard, score, images, Buffer channels), reviews and merges the PR |
| 2026-12-12 | ADRs `0051` (Perks in the general channel) and `0052` (Telegram only for now) and the **Perk** glossary term | Researched WhatsApp delivery paths and presented the options, then drafted the ADRs | Chose the Perk name and Telegram only for now, reviews the PR |
| 2026-12-12 | ADR `0053` (Perks in related Niche channels), spec `004-v0-4-distribution-in-brazil`, international spec moved to `005`/`v0.5.0`, milestones and issues `#130–#150` | Drafted the ADR, spec, plan, tasks and issues from ADRs `0042–0053` | Chose niche Perks by relation, approved the next step (spec and issues), reviews the PR |
| 2026-12-12 | ADR `0054` (Offer Outbox, recording the uirasu side of the sister project ADR 0004), Amended-by notes, verifier fixes on PR `#152` | Drafted the ADR from the owner decision recorded in the sister project | Decided the Offer Outbox format in the sister project grilling, reviews the PR |
| 2026-12-12 | ADRs `0055` (Worker in TypeScript), `0056` (Pillow), `0057` (workers.dev first) and the domain correction in ADR `0009` | Presented the options, checked domain availability, drafted the ADRs | Chose TypeScript, Pillow and starting on workers.dev, reviews the PR |
| 2026-12-13 | First release `v0.1.0` (#123, #155, tag and GitHub Release) and DORA metrics (#14) | Prepared the CHANGELOG and README, smoke-tested the wheel in a clean environment (found and fixed the packaged demo), drafted the release notes, the DORA script, tests, and workflow | Chose what `v0.1.0` contains and how it is published, the DORA publishing path (k3), reviews and merges the PRs |
| 2026-12-13 | Path containment in the configuration loader (#158): tests first, sabotage cases, CHANGELOG | Read the SonarQube Cloud finding, presented options A–D, wrote the tests and the fix | Chose option C (harden the code, then accept the finding in SonarQube Cloud if it remains), reviews the PR |
| 2026-12-13 | Spike `docs/affiliates/mercadolivre-magalu-spike.md` (#134) | Read the Mercado Livre affiliate terms in a browser session and the public Magalu partner pages, summarized the clauses that affect ADR 0043 | Reviews the note and decides again on Mercado Livre and Magalu before #135 |
| 2026-12-13 | ADRs `0058` (Perk type), `0059` (Offer Score sub-scores), `0060` (Worker folder and gate), `0061` (Mercado Livre and Magalu untagged for now) | Presented the options and drafted the ADRs | Chose 3A, 4A, 5A and to leave Mercado Livre untagged until the rest works |
| 2026-12-13 | Issues #166 (Telegram Source), #167 (Telegram Publisher), #168 (engine on the PC) and spec tasks `T062`–`T064` | Drafted the three issues and the tasks, and the open questions for the owner | Asked for the three issues; decides how the collector feeds the engine, how the private repository installs the engine, where the bot token is kept and how the engine runs on the PC |
| 2026-12-13 | ADR `0062` (`robots.txt` governs reading websites, not official APIs called with a token) | Found that `api.telegram.org/robots.txt` disallows every path, presented options A–D and drafted the ADR | Chose option A (call the Bot API directly, as the forwarder does) |
| 2026-12-14 | ADR `0064` (Amazon Offers untagged until the product API) | Read the Associates rules summary, presented options A–D and drafted the ADR | Chose option A |
| 2026-12-14 | Single-Channel Stores (#176): ADR `0063`, Router, loader, Engine, tests first, sabotage cases, GLOSSARY, CHANGELOG | Presented options A–D, wrote the tests and the code | Chose option A (Shopee only), reviews the PR |
| 2026-12-14 | Fixes from the Gemini 4 Neon second review of PRs #103, #119 and #120: glued installment and zero price in feeds, replay keeps the saved Offer, cancelled request outcome; tests first and sabotage cases | Ran the review, checked each finding in the code, wrote the tests and the fixes | Asked for the review and its fixes; reviews the PR |
| 2026-12-15 | Great Deal by price drop (ADR `0069`): `PriceDropRules`, `clean_baseline`, loader `[great_deals.price_drop]`, Engine, runner in-memory history, tests first, sabotage cases, GLOSSARY, CHANGELOG | Measured the uncategorized offers and backtested the drop thresholds on the collector's data, presented options A–D, wrote the tests and the code | Found the community signal not valid for the general channel, chose the price drop against the product's own history, reviews the PR |
| 2026-12-15 | ADR `0070` (Coupons as their own type, #192) | Measured the coupon posts in the collector's data, presented options for the type and the four follow-up questions, drafted the ADR | Chose the Coupon type with only its facts (no channel announcements, no other affiliate's link), read in the engine, store coupon page as link, edit to ended by signal or validity, once per validity |
| 2026-12-15 | Coupons (#192): ADR `0071`, `domain/coupon.py`, `PostText`, coupon repository and migration 0004, `Formatter.coupon`, engine and clock task, tests first, property and sabotage cases, GLOSSARY, CHANGELOG | Measured 30 days of real coupon posts, presented the eight follow-up decisions, wrote the reader and the engine (Opus) and part of the tests (DeepSeek via OpenCode) | Decided ADR 0070 and 0071, approved the coupon page list (Mercado Livre only), reviews the PR |
| 2026-12-15 | `MessageRejectedError` (ADR `0072`): `ports/publisher.py`, `Engine` per-destination isolation, `runner.py`, tests, CHANGELOG | Presented options A–D for per-message channel rejections, drafted ADR `0072`, tests, and implementation | Chose option D (dedicated error in the `Publisher` port, keeping configuration errors fatal), reviews and merges the PR |
| 2026-12-15 | Copag Loja URLs, additional affiliate shorteners, and expanded coupon store aliases (`domain/url.py`, `domain/coupon.py`, `formatting/formatter.py`, tests, CHANGELOG) | Audited 30 days of channel traffic to find blocked hosts and missing coupon aliases, drafted code and tests | Asked to apply the mapped technical improvements, reviews and merges the PR |
| 2026-12-15 | SonarQube fail-closed CI (ADR `0073`) and ADR `0059` seller sub-score alignment (`.github/workflows/ci.yml`, ADRs, CHANGELOG) | Presented options 1A–1C and 2A–2C from the second-opinion review, drafted the CI change and ADR updates | Chose 1A (fail closed when `SONAR_TOKEN` is missing; register Dependabot secret) and 2A (`verified`=100, `caution`=20, `unreported` omitted), reviews and merges the PR |
| 2026-12-15 | Thirteen verified Brazilian vertical retailers (`domain/url.py`, `domain/coupon.py`, `formatting/formatter.py`, tests, CHANGELOG) | Verified real product URL patterns from 30-day collector samples for beauty, pharmacy, national retail, tools, and digital games, drafted code and tests | Authorized implementing mapped technical improvements and squash-merging once green |
| 2026-12-16 | Observability Level 2 pilot (#199, #200): ADR `0074`, `FeatureFlagPort` + PostHog Cloud adapter, `OpsAlertPort` + Telegram admin alerts, `OpsWatcher` (3A + 3C shadow mode), Engine/runner hooks, tests, CHANGELOG | Presented alternatives for layered observability, external feature-flag backends, alert channels, and watcher authority; drafted ADR `0074`, tests, and implementation | Chose layered Option B, PostHog Cloud (1C / A), Telegram admin alerts (2A), and 3A safe kill switches with 3C shadow mode to measure false positives before broader autonomy; reviews and merges the PR |
| 2026-12-17 | Comparable variant price evidence (#211, ADR 0083): `domain/watch_evidence.py`, history service, alert formatting, integration, unit and property tests, CHANGELOG | Drafted implementation and tests from the approved issue and ADR | Authorized implementing decided issues, reviews the PR |
| 2026-12-17 | Optional delivery queues and subscriber dispatch (#210) | Codex implemented scheduling, Engine integration, synthetic tests and documentation | Selected ADR 0082 and retained review and merge responsibility |
| 2026-12-17 | Watch chat (#207): `ports/watch_chat.py`, `app/watch_chat.py`, in-memory chat sessions, pt-BR chat texts, the `WatchSuggestions` extension point for #208, tests first, property and sabotage cases, CHANGELOG | Wrote the integration contract for the transport, the conversation flow, tests and code on top of #202/#204 | Chose both commands and guided buttons (D3.1 C, ADR 0080), the private-chat identity validated by the transport, and to build the transport (#209) separately; reviews and merges the PR |
| 2026-12-17 | Watch suggestions (#208): `app/watch_suggestions.py`, family variants in `domain/subscriber_watch.py` and the SQLite store, unit, property, integration and sabotage tests, CHANGELOG | Drafted implementation and tests from the approved issue design | Authorized implementing decided issues, reviews the PR |
| 2026-12-17 | Shopper action (#212, ADR 0088): `domain/shopper_action.py`, `AlertMessage.action`, Formatter stale warning, Engine and subscriber delivery wiring, terminal labels, demo timeline, unit, property, integration and sabotage tests, cart research in the README | Researched official cart links, drafted implementation and tests after the owner's decisions | Decided D1 A, D2 i, D3 6 h; reviews the PR |
| 2026-12-17 | Watch chat on Telegram (#207): ADR `0087`, `PilotChat` with invite code, `subscribers` table (migration 0003), `SubscriberAddressBook` delivery, `RecipientBlockedError`, `TelegramWatchChat`, `attach_watch_chat`, fail-closed `enable_watch_chat` flag, unit, integration, property and sabotage tests, README, CHANGELOG | Claude (Opus) wrote the tests and the code, raised three architecture questions with options and drafted ADR `0087` | Decided ADR 0086 (invite code, subscriber table) and ADR 0087 (D1 B: core piece wired by the private motor; D2 A + D: contract error plus `my_chat_member`; D3 B: random owner id), reviews the PR |
| 2026-12-18 | Source provenance (#138, ADR 0044): `provenance/` report, `first_sightings` in both price-history stores, synthetic unit, property and integration tests, three sabotage cases, CHANGELOG | Codex implemented the report, history queries and synthetic tests; Claude (Opus) reviewed them against the issue and ADR 0044 and added the sabotage cases | Defined provenance in ADR 0044, reviews the PR |
| 2026-12-18 | Offline primary-product evaluation (#213) | Codex drafted scoring, synthetic labels, comparison and tests; Claude applied the owner's label criterion, added the leading-bonus rule, combo labels and their tests | Owner chose module placement and JSONL and reviewed the labels (2026-12-21). Code review pending |
| 2026-12-18 | Free watch allowance (#205) | Codex implemented the transactional limit and chat feedback, with regression tests | ADR 0084 approved, code review pending |
| 2026-12-18 | Egress HTTP Gateway docs (#38): `docs/egress-gateway.md`, MkDocs navigation, links from the architecture page and README, CHANGELOG | Claude drafted the page from the gateway code and ADRs 0003, 0015, 0062, 0065 and 0067, checked that `aiohttp` ignores `HTTPS_PROXY` and honors `SSL_CERT_FILE`, ran the metrics example against `example.org`, and built the site with `mkdocs build --strict` | Requested the page through issue #38; reviews and merges the PR |
| 2026-12-17 | Variant suggestions in the watch chat (#208 bridge, closes #207): `app/evidence_watch_chat.py` finished from the owner's WIP commit, pt-BR evidence texts, `attach_watch_chat` wiring, integration, property and sabotage tests, CHANGELOG, README | Claude (Opus) cherry-picked the WIP, added types and texts, moved the chat tests to their own module, wired it and wrote the tests | Wrote the WIP bridge, decided ADRs 0081, 0083 and 0087, reviews the PR |
| 2026-12-18 | Coupon concurrency and ending fixes (ADR 0070, ADR 0071): per-coupon lock and ended-edit retry in `app/engine.py`, per-coupon isolation in the clock tick, integration tests that fail on the previous code, sabotage cases, CHANGELOG | Claude (Opus) finished an interrupted session's WIP, rebased it on `main`, reviewed the concurrency, found and fixed the clock head-of-line blocking, and wrote the tests | Reviews the PR and decides the merge |
| 2026-12-18 | Product key capacity collisions after currency prefixes | Codex reproduced the saved Hypothesis failure and updated the price pattern and regression tests | Review pending |
| 2026-12-18 | Code review eval set (ADR 0092): `.claude/code-review/eval/`, ADR, CHANGELOG | Claude (Opus) searched the history for fixed bugs, reproduced three of them on the old code, wrote the cases and ran the first evaluation | Chose to keep the set in the repository and to run one Opus review per case; reviews the PR |
| 2026-12-19 | Title signature fix (#241) and ADR 0093: `domain/product_key.py`, unit, property and sabotage tests, CHANGELOG | Claude (Opus) wrote the failing tests first, changed the signature rules, measured the effect on a read-only copy of the live database and laid out the options for the stored history | Chose to keep the stored price history as it is (ADR 0093); reviews the PR |
| 2026-12-21 | Bilingual README: `README.pt-BR.md`, language selector, CHANGELOG | Claude translated the English README without adding facts and checked that both versions have the same links, headings and tables | Chose an English cover with a Portuguese sibling and an untranslated documentation site; reviews the PR |
| 2026-12-21 | December dependency update: Vitest 5 in the Worker, two GitHub Actions, three Python tools, CHANGELOG | Claude read the failing CI logs and the release notes, regenerated the lockfiles with uv and npm, and ran the Python and Worker checks and StrykerJS | Owner authorized the merge with every check green; no line-by-line review |
| 2026-12-21 | Combos of two main products reach both niche channels (ADR 0094): classifier, router, engine, `combo_keywords`, unit, integration, property and sabotage tests | Claude wrote the tests, the code and the ADR, and chose the recognition rules | Decided that a combo goes to both channels and the main-versus-bonus criterion; review pending |
| 2026-12-21 | Word order defect in title signatures and the failing scheduled mutation run: `domain/product_key.py`, unit, property and integration tests, `pyproject.toml`, CHANGELOG | Claude wrote the failing tests first, fixed the signature, read the failed run logs and ran mutmut locally | Asked for both fixes; review pending |
