# Changelog

All notable changes to **Uirasu** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

> **Project history note:** An initial collector/forwarder prototype was built
> in a separate private repository on 2026-12-07 and 2026-12-08. This public
> engine repository started on 2026-12-09 and is being constructed
> incrementally issue by issue; `v0.1.0` is its first release.

## [Unreleased]

### Decided

- ADR 0120: a personal alert about a post that lists several products goes out with a line that asks to check the price, when its Source could not tell which item the price belongs to. Public messages do not change.
- ADR 0119 (part of #41): adopt Scenario 1 — integrate Awin first (covering KaBuM!, Gigantec, Shop Samsung, and Motorola through official channels) and build on Uirasu's existing price history, target-price alerts, and GTIN cross-store comparison on the Storefront instead of a PC build wizard or scraping blocked retailers; `awin.toml` (`UIRASU_AWIN`) starts disabled (`enabled = false`) and reads the API token only from `AWIN_API_TOKEN` or a mode-`0600` `AWIN_API_TOKEN_FILE`.
- ADR 0118: a price is compared with the usual one of its product only when the Source says that it can be, in a new optional field of the Offer, with no migration.
- ADR 0117 (amends ADRs 0005 and 0112): an Offer that looks like a pricing mistake is published with a warning, never held; the extreme discount is 90% below the reference instead of 60%; an expensive kind of product at or below a ceiling of the retailer in its link may get the warning with no reference price; and what the price alone says never changes where the Offer goes.
- ADR 0114 (#137): the owner receives the doubtful Offers in a channel only for them, each with the reason, for a trial period.
- ADR 0113 (#66, #67): purchasing starts with one-tap alerts and Shadow Purchases; Nubank para IAs is the next channel to evaluate, and AliExpress is no longer the first one (amends ADRs 0017 and 0018). The owner approves every payment.
- ADR 0112 (#141): after a period, a Tracked Link opens a page with the original product and similar current options; it never redirects to another product, and it says that its links are affiliate links.
- ADR 0111 (#137): an Offer with a doubtful title is marked by its Source and reaches only the owner.
- ADR 0110 (#142): the Storefront receives the whole Offer with a revision number, in a request signed with HMAC-SHA256, a time and a single-use number.
- ADR 0109 (#137): a public title keeps only the product, brand and model.
- ADR 0108 (#252): a failed Offer Outbox write is skipped, and the operator is alerted.
- ADR 0103 (part of #44): the configured LLM API is exempt from `robots.txt`, only at or under the `base_url` of `enrichment.toml` and never after a redirect; every other request still obeys it.
- ADR 0099: a link preview uses the clean Canonical URL, never an Affiliate Link.
- ADR 0098: a Source may suggest a Niche for an Offer; the engine uses it only when no Niche rule decides.
- ADR 0097: the advertising notice stays in each channel's description, not in each post; Shopee requires content that earns commission to be identified, so this may not be enough.
- ADR 0096: coupons copied from other channels keep being published for every store; the owner accepts the risk of losing commission on them.
- ADR 0095 (#46, #136): Shopee Affiliate Links are built from the affiliate id now and through the official API later, with one Attribution Tag (`sub_id`) per channel.
- ADR 0093 (#241): when the title signature changes, stored price history stays where it is; the 20 of 11,296 products whose signature changed start a new history, and nothing is migrated or deleted.
- ADR 0092: the code review eval set lives in `.claude/code-review/eval/`, with three pull requests that shipped a bug (#120, #194, #82) and one with no known bug (#88); runs are started by hand. First baseline: 2 of 3 bugs caught.
- ADR 0091 (#149): the Offer Outbox line contract. Structured facts (store, price in minor units with currency, reference price, 90-day median) travel in a new optional `AlertMessage.facts` filled by the Formatter (P1 b); no image in schema v1 (P2); an edit appends a new line with the same `publication_id` and the next `revision` (P3); `jsonschema` is a development dependency only (P4); the schema lives in `schemas/offer-outbox/v1.schema.json`, the Publisher is the `offer_outbox` entry point and its file is the Destination's `target`, with `schema_version: "1.0.0"` on every line (P5).
- ADR 0087 (#207): the core offers `attach_watch_chat` and the private motor wires the token, invite code and flags (D1 B); `RecipientBlockedError` joins the Publisher port and `my_chat_member` updates mark blocks and unblocks (D2 A + D); each subscriber's owner id is random (`s-` + 16 hex) and the Telegram id lives only in the `subscribers` table (D3 B).
- ADR 0074: external feature flags behind `FeatureFlagPort` with PostHog Cloud local evaluation and fail-safe fallback (1C / A), private Telegram admin alerts behind `OpsAlertPort` (2A), and the 3A `OpsWatcher` with 3C shadow mode to measure false positives before granting broader autonomy (#199, #200).
- ADR 0073: the `SonarQube Cloud` CI job fails closed when `SONAR_TOKEN` is missing (Dependabot runs use the Dependabot `SONAR_TOKEN` secret), preventing silent false greens.
- ADR 0059 (amended): **Seller Reliability** sub-scores align with `domain/seller.py` (`verified` = 100, `caution` = 20, `unreported` omitted under the missing-data rule).
- ADR 0072: `MessageRejectedError(destination_id, reason)` in the `Publisher` port isolates a single rejected message per Destination without retries or crashing the runner, while configuration and permission errors still stop the runner.
- ADR 0071: the `PostText` Source event carries only a post's text; an edited post is sent again to end its Coupons; stores and coupon pages live in the domain (a store without a page publishes the code alone); `AlertKind.COUPON` with a `classification = "coupon"` rule; tables `coupons` and `coupon_publications` (migration 0004); a clock task every 10 minutes; one message per Coupon; a percentage keeps its cap (#192).
- ADR 0070: a Coupon is its own type, recognized by the engine and published only with its facts (store, code, discount, minimum, validity), with the store's coupon page as link, edited to ended by source signal or written validity, once per validity (#192).
- ADR 0069: an Offer is also a Great Deal when its price is at least `min_drop_percent` below the clean median of its own price history (`[great_deals.price_drop]` in `routing.toml`); the community signal becomes optional (amends ADR 0030).
- ADR 0066: until an official API delivers the image, the post carries the photo from the app's own link preview, inside the post, with the link in a button (amends ADR 0049).

### Fixed

- `AWIN_API_TOKEN_FILE` (`uirasu.config.awin`) is now explicitly refused on Windows with a clear `ConfigError` instructing the operator to use `AWIN_API_TOKEN`, because `chmod` on Windows cannot enforce mode `0600`; strict `0600` enforcement on POSIX is unchanged (#41).
- Price Mark of an Offer that the owner had already received alone (ADR 0118, off by default): a mark that the database refuses to store no longer stops the Source at every round, and only the price of that twin leaves the baseline, not another one that its Source sent in the same second.
- A published message that someone deleted in its channel no longer stops the Source or keeps the coupon clock retrying: the edit is skipped with a warning, the other Destinations get theirs, and the Coupon is marked as ended (#279, ADR 0072).
- A link too long for a message no longer stops the engine: that Destination is skipped with a warning and the next posts go on. Shopee's `gads_t_sig`, an ad signature of 500+ characters that made such links, is stripped from the Canonical URL. A coupon over 300 characters makes the post malformed, and a Canonical URL that does not fit is left out of the preview.
- The run closes its Publishers when it ends (an optional `close()`), so the HTTP session of the `StorefrontPublisher` no longer stays open; one that fails to close is logged and hides nothing. When a Source fails, the others are stopped first (#142).
- Planted defects in the sabotage suites no longer reuse the bytecode of the original file, and the budget test always tries a third call after two errors: both made a sabotage run fail now and then.
- Title signatures no longer depend on word order when a word has a letter outside the signature's alphabet (`Þ`, `Ø`, Cyrillic): what is left of it (`TOÞ` -> `to`) is a piece of a longer word, so it is never a direction word or part of a noise phrase. Stored price history is not migrated (ADR 0093).
- The scheduled mutation run checks mutants again: `CHANGELOG.md` is copied into `mutants/`, and a property test that was a class method, which Hypothesis refuses when mutmut runs the suite twice in one process, is now a module function.
- The scheduled mutation run collects the tests again: `schemas/` is copied into `mutants/`, and a unit test fails when the tests read a repository path that mutmut does not copy. The stdio tests hand the MCP client the current `stderr`, so they also pass on mutmut's second pytest run in one process.
- Title signatures no longer merge distinct products (#241): a gift card keeps its face value (`Gift Card Steam R$ 50` is not the R$ 100 card) while an amount after `por` and later amounts stay the offer price; `off` and `free` are noise only inside discount and shipping phrases (`Off-White`, `Free Run`); a direction word (`para`, `pra`, `to`) marks its target, so `HDMI para VGA` is not `VGA para HDMI`, while the other words still move freely (`Capa para iPhone 15 preta` is `Capa preta para iPhone 15`); and a money discount such as `R$ 50 OFF` or `-15% OFF` is removed as a whole, while the `Off` of `Off-White` stays. A retailer id outside the native key format (`loja-x`) now falls back to the title instead of failing.
- Shopee affiliate landings `/opaanlp/<shop>/<item>` on the store domain now resolve to a product link with the `/product/<shop>/<item>` canonical URL and no query, so the resolver stops at the `Location` instead of asking for a page Shopee's `robots.txt` refuses. Product-like paths on the Shopee shortener still require a redirect (#234).
- Coupons (ADR 0070, ADR 0071): two Sources posting the same code at once publish it once (a lock per store and code covers the lookup and the delivery); an ended edit is sent before the Coupon is marked ended, so an edit that exhausted its retries is tried again on the next clock tick and never twice at once; one Coupon whose edit keeps failing no longer holds back the other expired Coupons of the tick; a repeated comment about an ended code, or a bare "acabou" under a post with several codes, no longer ends a sibling code that is still live.
- Title signatures keep capacities after a currency prefix so that `USD 1GB` and `USD 2GB` stay distinct.
- Pichau is a recognized store: its own shortener (`pruuu.me`) resolves to the product slug without requesting the page, which answers robots with 403 (otherwise every Pichau offer was refused after #184).
- The short-link resolver tries `GET` when `HEAD` arrives nowhere (`link.amazon` answers `HEAD` with 404) and raises `UnresolvedLinkError` when the link does not reach a store page (an error status, or a 200 off any recognized store), instead of handing back the short link with another affiliate's tag.
- Terabyte links drop `p=` (the partner id of the program, another channel's commission) and `ts=`.

### Changed

- The `pt-BR` warning of a possible bug is now "Possível bug de preço: pode ser erro do anúncio, ou a loja pode cancelar e devolver o valor. Confira no site.", in every alert that carries it, and the example `extreme_discount_percent` goes from `"60"` to `"90"` (ADR 0117).
- The page of an old Tracked Link no longer lists an Offer that carries a warning, because the list has no room for it; before, only a **Possible Price Bug** was left out (ADR 0117).
- Dependencies: Vitest and its Istanbul coverage provider move to 5.1 in the Worker, `sonarqube-scan-action` to 9.0.0, `upload-pages-artifact` to 5.0.1, and Hypothesis, Ruff and MkDocs Material to their latest releases. TypeScript stays on 6 because `typescript-eslint` supports `<6.1.0`, and the container stays on Python 3.13 because CI does not test 3.15.
- Without a state file, the runner keeps the price history in memory, so `[great_deals.price_drop]` and the anomaly detector work in the demo too.
- The niche tag of an alert is in the market language (`#perifericos`, `#moda`), from a per-locale table; a Niche with no tag in that language gets none, never its English id (ADR 0032).
- The short-link resolver stops at the first product link it finds in a redirect and takes it from the `Location` header, without requesting the store page or its `robots.txt` (ADR 0065).

### Security

- `uirasu.app.log.redact` now masks PostHog project (`phc_`) and personal (`phx_`) API keys before logs or operational alerts are emitted (#200).
- The configuration loaders refuse any configuration file that resolves outside its folder (the `--config` folder, and the folder of `feeds.toml`): links to other folders, subfolders or system files, or anything that is not a regular file (#158).

### Added

- **Price of an unknown item** (ADR 0120): a Source may set the new optional `price_item_unknown` of `RawOffer` when a post lists several products and it could not tell which one the price belongs to. The alert of a Subscriber Watch then starts its warnings with "Post com vários produtos: confira o preço deste". No alert is dropped, nothing public changes, and there is no migration. Without the field nothing changes.
- **Awin groundwork (`#41`, ADR 0119):** `CanonicalUrl` (`domain/url.py`), `STORE_ALIASES` (`domain/coupon.py`), and `STORE_NAMES` (`formatting/formatter.py`) now recognize **Gigantec**, **Shop Samsung**, and **Motorola**, including unwrapping `awin1.com/cread.php?ued=...` redirects with zero network calls; `RawOffer` accepts an optional `gtin` passed through `OfferNormalizer` to `resolve_product_key` (with sabotage tests guarding invalid and restricted barcodes); and `uirasu.config.awin` validates `awin.toml` (disabled by default, `config/examples/awin.toml`) and loads tokens only from `AWIN_API_TOKEN` or a mode-`0600` `AWIN_API_TOKEN_FILE`.
- **Price Mark** (ADR 0117): with the optional `store_max_price` and `expensive_product_types` in `[price_bug]` of `classification.toml`, an Offer whose name starts with one of the types gets the warning at or below the ceiling of the retailer in its link, in the currency of the Offer and even with no reference price. It stays a Promotion with the same Destinations, out of the baseline and never bought automatically. Without the two keys the trigger does not exist; a ceiling without types is a configuration error.
- **Usual Price** (ADR 0118): with the optional `[price_bug.history]`, an Offer at least `extreme_discount_percent` below the median of its product's earlier prices gets the same mark, only when its Source set the new `price_comparable` of `RawOffer` and its link gives the store's own product identifier. Without the section or the field nothing changes. When the history cannot be read for it, the Offer goes out without the comparison and the log says so. The first message of a post decides: later messages and edits of the post say the same, and the baseline follows it. The clean price that a personal-only twin recorded leaves the baseline with the mark. The price history gains `exclude` and `is_excluded`, with no migration.
- `PurchasePolicy` (part of #66, ADR 0017): fixed rules that say whether a **Resale Opportunity** may be bought (minimum **Net Margin**, caps per purchase, day, month and available capital, allowed retailers, `verified` seller, no **Possible Price Bug**, no repeat, quantity 1), naming every rule that failed. Nothing uses it yet and nothing is bought.
- **A channel only for doubtful Offers (#137, ADR 0114):** a Routing Rule with `marked_only = true` applies only to an Offer marked `personal_only`, and `personal_only_reason` tells the owner in the message why the title is doubtful. Without them, routing and messages do not change. In every configuration, a personal and a public Destination with the same publisher and target are now refused.
- **Storefront Worker, signed push (#142, ADR 0110):** `POST /api/offers` takes the whole Offer in a signed request and keeps only its newest revision; the contract, examples and signature vectors are in `schemas/storefront-push/`. The Worker entry point now exports only its handlers, without which the Workers runtime did not start.
- **`StorefrontPublisher` (#142, ADR 0110):** the `storefront` plugin pushes the whole Offer to the Storefront Worker on publication and on every edit. A retry after a lost answer keeps the same Offer, ended Offers carry no notice, and personal Destinations and alerts are refused. No Destination uses it yet.
- **Page of an old Tracked Link (#141, ADR 0112):** after `TRACKED_LINK_PERIOD_DAYS` (7 by default), a Tracked Link opens a page with the original product, the notice that the price may have changed, and up to six current options of the same niche. Its button still redirects to the same Affiliate Link. No store is enabled yet.
- **Personal-only Offers (#137, ADR 0111):** an Offer marked `personal_only` by its Source reaches only the owner's personal Destinations, never a channel, a watch subscriber or the enrichment model, and does not stop a later Offer with a good title from being published.
- **Facts-only republication (#137, ADRs 0044, 0109):** monitored Telegram Sources (`plugin = "telegram"`) are eligible for third-party publication by default; `third_party_republication = false` turns one off, and other plugins stay opt-in. A guard and its sabotage suite check that source text and photos never reach a message.
- **Offer Outbox failures (#252, ADR 0108):** a failed write (damaged file or disk error) is skipped, the channels continue, and the operator gets one alert per file per hour.
- **Read-only MCP server (#59, ADR 0022):** `python -m uirasu.mcp`, in the optional `uirasu[mcp]` extra, serves `search_offers`, `get_price_history` and `check_resale_margin` over local `stdio` from a database opened read-only. `DealAssistant` answers "is there a deal for X?" from those reads and never states a price that is not recorded. `PriceHistoryRepository` gains `search_products` and `latest_urls`.
- **Trained Stage 2 classifiers (#43, ADR 0019):** `python -m uirasu.ml`, in the optional `uirasu[ml]` extra, trains, evaluates and saves TF-IDF classifiers for Niches and comment signals, offline and with `skops` files that run no code when loaded. On the synthetic test titles the macro F1 is 0.68, against 0.82 for the Niche rules, so the engine keeps using the rules.
- **Asynchronous Phase 2 enrichment (#44, ADRs 0020, 0103):** with `enabled = true` in `enrichment.toml`, a summary from an OpenAI-compatible API or a local Ollama is added to a post after it is published. The queue is bounded, a 429 pauses every call, and a summary with a new number, link or coupon is dropped. Off by default.
- **Model routing, cache and daily spending cap (#61, ADR 0021):** Phase 2 tries the cache, the local classifier, a cheap model and then a strong one. The cost of each call is reserved before it is sent, new calls stop at `budget.daily_usd` (UTC day, kept in SQLite by migration 0005), and a 429 pauses the round without switching models. A remote address now needs a positive cap, prices for each model and `--database`.
- **Benchmark of the three classifier stages (#45, ADR 0008):** `python -m uirasu.ml benchmark` compares the Niche rules, the trained classifier and an LLM on the same 280 synthetic titles, offline, from recorded answers of a local Llama 3.2 3B. Macro F1: rules 0.82, trained 0.68, LLM 0.21. Method, tables and limits are in `docs/ml-benchmark.md`.
- **Offer traces (#60, ADR 0023):** with an OTLP endpoint in the environment and the optional `uirasu[observability]` extra, each Offer is traced from normalization to publication and Phase 2, with latency, tokens and estimated USD cost per LLM call. Titles, texts, links, channel ids and error messages are never recorded, and a tracing failure does not stop a publication. Off by default.
- **Installable agent plugin (#62):** `uirasu.plugin` ships a Claude Code plugin with the MCP server and the `uirasu-deals` skill. `python -m uirasu.plugin validate` refuses any other tool, command, file or `env` entry, and `export --out FOLDER` copies the plugin to a new or empty folder. In Claude Code only the validation of the plugin was run, not a conversation with it. `docs/agent-plugin.md` also covers Antigravity and Orca, whose steps are not tested yet.
- `AlertMessage.preview_url` (ADR 0099): set only when the link carries an affiliate id, for Publishers that build a link preview. Nothing changes without an id, and the Offer Outbox line is unchanged.
- `RawOffer.suggested_niche` (ADR 0098): an optional Niche from the Source, used for Offers and watch alerts only when no rule of `niches.toml` matches the title. Perks ignore it, a Niche outside the taxonomy is ignored with a warning, and records stored before the field still load.
- **Shopee Affiliator (#46, ADR 0095):** `--affiliator shopee` with `SHOPEE_AFFILIATE_ID` set tags product links of `shopee.com.br` for third-party Destinations, with the Destination's `attribution_tag` from `routing.toml` as `sub_id`. Off without the id. **Breaking for Affiliator plugins:** `affiliate(url, destination)` receives the Destination and may return `None` to leave a link as it is.
- A combo of two main products of different niches ("Tablet e notebook") reaches both niche channels; bonuses, compatibilities and two-in-ones do not count, and single-channel stores still get one channel. `niches.toml` names the main products in the new optional `combo_keywords` key (ADR 0094).
- Offer Cards and official product images (#146, ADR 0049), off by default (`enable_offer_cards`), in the `uirasu[cards]` extra. The card is drawn in the owner's visual identity (ADR 0100): harpy header with the section and date, Newsreader, square photo plate, no advertising label (ADR 0097); Coupons get their own card, and a Promotion without a usable photo gets a card with its section. A store photo is used only when the caller gives its program. The dependency audit ignores `GHSA-rr9w-vmjp-9cg9` (Pillow) until the fix is released (#259).
- Compare primary-product rules and example routes offline on synthetic titles (#213, ADR 0089).
- **Offer Outbox Publisher (#149, ADR 0054, ADR 0091):** the `offer_outbox` Publisher appends every alert routed to its Destination as one JSON Lines line of the Offer Outbox, the file the owner's video project reads. Each line follows the published JSON Schema `schemas/offer-outbox/v1.schema.json` (also shipped in the package) and carries `schema_version`, the alert's text parts and its facts; a Phase 2 edit appends the next revision. Reading the latest revision and writing the next one happen as one step in a worker thread, so a cancelled edit can never make two lines share a revision; a file that ends in a cut line is never written after or rewritten; a `target` too long for the engine's publication id is refused before writing; an Offer price, reference or median below one minor unit (R$ 0,005), or a store id over 1000 characters, is left out of the facts, so its alert still reaches every Destination as before (`R$ 0,01` for the price). Integration (including the runner loading the plugin from `routing.toml`), property and sabotage tests validate every written line against the schema file, and the Docker CI job loads the plugin and its schema from the installed image. Off in the sample configuration, which shows how to add it.
- `README.pt-BR.md`, a Brazilian Portuguese version of the README, with a language selector under the title of both; `README.md` in English stays the canonical version (ADR 0009).
- Storefront Worker (`worker/`, TypeScript on Cloudflare Workers with D1): Tracked Links at `/<store>/<code>` record the click (link, Offer, Destination, time, country code, referrer host, device class; never the IP) and redirect with HTTP 302 to the stored Affiliate Link; unknown codes and links outside the store's allowed hosts answer 404 (no open redirect). No store is enabled until its linking rules are read. A daily cleanup deletes clicks older than 395 days (`docs/privacy.md`). Worker CI job (Prettier, ESLint, tsc, Vitest on Miniflare with LCOV coverage sent to SonarQube Cloud, `npm audit`), weekly StrykerJS job and Dependabot for npm (ADR 0090, #140).
- Perks (#139) use TOML title rules and a dedicated message. Free games, subscriptions and app promotions reach the general and related Niche channels without entering product price history.
- **Offer Score (#145, ADR 0048, ADR 0059):** `score_offer` gives an Offer a total from 0 to 100 as a weighted sum of discount against its own price history, Seller Reliability, commission rate, community signal and store, with a breakdown of each criterion's sub-score, weight and points. Weights and scales live in `scoring.toml`; a criterion without data (`unreported` seller, unknown commission, unlisted store) is left out and the other weights are renormalized. Not yet wired to any outlet.
- Enforce three watch families per free subscriber. Confirmed variants share a
  slot, pausing keeps it and deletion releases it (ADR 0084, #205).
- **Egress HTTP Gateway docs (#38, ADR 0003):** `docs/egress-gateway.md`, in the MkDocs navigation, explains the gateway's architecture and request path, its SSRF, `robots.txt`, rate-limit, redirect and cache guarantees, the structured `RequestRecord` metrics and `snapshot()`, and how to inspect its traffic with mitmproxy's local capture mode during development (the gateway ignores `HTTPS_PROXY`), with the rules for handling captured flows.
- **Shopper action (#212, ADR 0088):** every alert carries an optional `AlertMessage.action` (URL, `product` or `cart`, reason) and `link` always equals its URL; the terminal Publisher labels it "Abrir na loja" or "Abrir carrinho". No retailer documents a usable official cart link today, so every action opens the product page (research in the README); an offer seen more than 6 hours before the alert warns that the price may have changed. Uirasu never orders, submits credentials or marks a purchase. The demo runs on its scripted timeline.
- **Variant suggestions in the watch chat (#208, #207):** `EvidenceWatchChat` shows the original's 45-day price evidence and up to three evidence-backed variants on the summary of a new or edited watch; each variant is a toggle that replaces the confirmation token, the selection is checked again on [Save] (owner, draft, target watch, evidence version, evidence under a day old for accepted variants) and anything else answers "expired" and saves nothing. A failing history lookup leaves manual setup working. `attach_watch_chat(..., aliases=..., evidence=...)` turns it on with the curated aliases and the lookup the private motor supplies.
- **Source provenance (#138, ADR 0044)** reports each source’s first-post rate by Product Key, repeaters and delays in seconds. The most frequent sole leader suggests an upstream source. Ties leave it unknown.
- **Watch chat on Telegram (#207, ADR 0086, ADR 0087):** `attach_watch_chat` connects `WatchChat` to the bot's single `TelegramPolling` reader. `PilotChat` is the pilot's door: `/start <code>` with the invite code (compared in constant time, never stored or logged) registers a newcomer, without it the bot explains how to get one and stores nothing, `/start` alone brings back someone who stopped, and `/parar` stops alerts while keeping the watches. A `subscribers` table (watch store migration 0003) keeps the Telegram id, when the person joined and whether they stopped or blocked the bot; `SubscriberDelivery` reads the private address from it (`SubscriberAddressBook`) on dispatch and again before sending. `TelegramWatchChat` maps updates to `ChatText`/`ButtonTap` and `ChatResponse` to `sendMessage`/`editMessageText` with inline keyboards and `answerCallbackQuery`, through the shared `DeliveryQueues`; a replayed `update_id` is not handled again and only missing replies are sent. The intake reads only while the `enable_watch_chat` flag is on: off by default, and off while PostHog fails (`FAIL_CLOSED_FLAGS`).
- Optional Engine delivery queues (#210, ADR 0082) alternate editorial and personal sends under shared limits. Subscriber alerts recheck ownership and watch revisions on retries and reuse publication receipts across replays.
- **Watch chat (#207, ADR 0080):** typed commands (`/novo`, `/alertas`, `/editar`, `/pausar`, `/retomar`, `/excluir`, `/mensagem`, `/cancelar`) and guided inline buttons reach the same `SubscriberWatches` operations through `WatchChat.handle`, which takes a `ChatText` or `ButtonTap` that the transport adapter validated as a private chat and returns a `ChatResponse` for that chat only (no recipient field). The owner comes from an injected `OwnerResolver`, never from the chat id itself. Create, edit, alert text and delete show a summary with [Save] [Cancel] first; a confirmation token lives only in its owner's session (`WatchChatSessions`, in memory by default with a time limit and an owner bound), so foreign, replaced or expired buttons answer "expired", and watch buttons carry the revision so an older message cannot overwrite a newer change. Repeated confirmations save once (store `request_id` = `chat-<token>`), repeated pauses change nothing and a locked store changes nothing. A `WatchSuggestions` extension point offers opt-in variants on the summary of a new watch for #208: nothing is added without a tap, and a failing provider leaves manual setup working. The Telegram transport is #209.
- **Watch Suggestions (#208):** while configuring a Subscriber Watch, `WatchSuggestions` proposes at most three variants of the same family backed by comparable promotion days in the trailing 45 days (at least 14 common covered days and three candidate promotion days), shows coverage and evidence, and saves alternatives only after explicit confirmation; the selected variants count as a single family watch, user filters are preserved, and setup stays manual when the aggregate is missing, stale or ambiguous.
- **Watch Templates (#204, ADR 0077):** a Subscriber Watch owner can replace its alert line with plain text using only `{product}`, `{price}`, `{store}` and `{ceiling}` (`WatchTemplate`), preview the exact line before saving, and restore the default. Unknown fields, recipient fields, expressions, conversions, format specs, control characters and texts over 280 characters or 5 lines are refused. Values are inserted once as data and the Publisher escapes the result. Missing values become empty text, and a template that renders nothing falls back to the default line. Watches saved before this change (watch store migration 0002) and `watches.toml` rules keep the default line. Only the owner can save or preview a template.
- Comparable variant price evidence (`domain/watch_evidence.py`, ADR 0083, #211): `VariantIdentity` keeps family, market/currency, condition, size, edition and color (unknown color never equals a known one); `summarize_variant` reports the trailing 45-day median, minimum, clean sample count and actual coverage while marking a partial window; `evaluate_price_drop` applies ADR 0069 separately (at least 25% below the clean median of the preceding 90 days with at least three clean samples), independent of the display period and editorial routing. Watch alerts read the existing listing history and count unchanged reposts per source once, including in the drop baseline.
- **Subscriber Watches (#202):** owner-scoped watches in a dedicated SQLite store in WAL mode (`SqliteSubscriberWatchStore`, its own migrations and application id, so it refuses the editorial state file), with the `SubscriberWatchRepository` port, the `SubscriberWatches` workflow (create, list, show, edit, pause, resume, delete) and a `SubscriberWatchMatcher` that keeps the last watches read when the store is locked. They reuse the #188 matching through the new `WatchCriteria`, never carry a recipient, refuse fields that pick one, make repeated requests idempotent by `request_id`, and refuse stale revisions. `watches.toml` rules are unchanged.
- `FeatureFlagPort`, `InMemoryFeatureFlags`, `PostHogFeatureFlags` (local evaluation with cache and fail-safe fallback), `OpsAlertPort`, `InMemoryOpsAlerts`, `TelegramAdminAlerts`, and `OpsWatcher` with `ShadowActionStore` (3A safe kill switches + 3C shadow mode for false-positive measurement), plus optional hooks in `Engine` (`enable_coupons`) and `runner.run_once` (#199, #200, ADR 0074).
- Telegram long polling with one local reader per token, restart-safe cursor and private sender checks (#209).
- Thirteen verified Brazilian vertical retailers in `domain/url.py`, `domain/coupon.py`, and `formatting/formatter.py` (`epocacosmeticos`, `amobeleza`, `paguemenos`, `drogasil`, `drogaraia`, `casasbahia`, `pontofrio`, `extra`, `vivo`, `asus`, `telhanorte`, `lojadomecanico`, `nuuvem`).
- Copag Loja (`copagloja.com.br`: `/<slug>/p` and `/checkout/cart/add?sku=<digits>`) in `domain/url.py`, four additional affiliate shorteners in `AFFILIATE_SHORTENER_HOSTS` (`link.nike.com.br`, `mercadolivre.com`, `aoferta.net`, `divulgador.magalu.com`), and expanded `STORE_ALIASES` / `STORE_NAMES` for coupons across already-recognized stores (Nike, Adidas, Netshoes, Centauro, Dafiti, Zattini, Terabyte, Pichau, AliExpress, Copag).
- `MessageRejectedError` in `uirasu.ports.publisher` and per-destination isolation in `Engine` and `run_once` so a single message rejected by a channel is logged and skipped instead of stopping all channels (ADR 0072).
- Coupons as their own type, published with their facts only, edited to ended by source notice or written validity (#192, ADR 0070, ADR 0071).
- **DORA metrics (`scripts/dora.py`, `.github/workflows/dora.yml`):** once a month
  and on demand, the four DORA metrics are computed from this repository's
  GitHub Releases, merged pull requests, `bug` issues, and revert commits, with
  each definition written in the report; the report goes to the run summary
  and a 90-day artifact, and the documentation site will publish it when it is
  built (#14, ADR 0012 publishing path k3).
- **Automated releases (`.github/workflows/release.yml`,
  `scripts/release_notes.py`):** pushing a `vX.Y.Z` tag on `main` checks that
  the tag names the package version, writes the notes from that version's
  CHANGELOG section, builds the wheel and the sdist, installs the wheel in a
  clean environment and runs the offline demo, and publishes the GitHub Release
  with both files and their checksums; a manual run rehearses every step
  without publishing. The steps are on the site's Releasing page (#154).
- **Documentation site (`mkdocs.yml`, `docs/`, `.github/workflows/docs.yml`):**
  MkDocs Material built with `--strict` on every pull request and deployed to
  GitHub Pages from `main`; the ADR navigation and index are built from the
  records themselves, root documents are published without copies, and the
  DORA Metrics page is generated at build time and refreshed monthly (#12).

- **Single-Channel Stores (`single_channel_stores` in `routing.toml`):** an
  Offer of a listed store (Shopee) reaches one third-party channel only: a Great
  Deal only the general channel, any other Offer only its niche channel, and the
  community signal never adds a second channel (ADR 0063, #176).

### Changed

- **README badges:** the stale "v0.1.0 in progress" status gave way to the latest
  release, the documentation build (linking the site), and DORA metrics badges;
  the README links the public documentation site.
- **SonarQube Cloud badges:** the SonarQube Cloud project is public, so the
  README shows its quality gate and coverage badges.
- **Decisions of 2026-12-13:** a Perk is its own type (ADR 0058); each Offer Score
  criterion becomes a 0–100 sub-score with its scale in TOML, and a criterion
  without data is left out (ADR 0059); the Worker lives in `worker/` with its own
  CI job (ADR 0060); Mercado Livre and Magalu Offers go out untagged for now
  (ADR 0061); `robots.txt` governs reading websites, not an official API called
  with a token, so the private Telegram Publisher calls the Bot API directly
  (ADR 0062).
- **Roadmap:** `v0.4.0` tasks T062–T064 connect the private Telegram Source and
  Publisher and run the engine on the owner's PC (#166, #167, #168).

### Fixed

- **RSS/Atom feeds:** an installment glued to the currency symbol (`12xR$ 30`) is no longer taken for the price, and a zero price (`R$ 0,00`) is skipped as `zero price` instead of reaching the engine as a malformed post.
- **Engine:** a replayed post finishes with the saved Offer and time, so a feed item without a date, sent again after a restart, no longer records its price a second time and skews the price history.
- **Egress HTTP Gateway:** a cancelled or unexpectedly failed request is counted with its own outcome, never as `ok`.

## [0.1.0] - 2026-12-12

### Changed

- Roadmap: new `v0.4.0` Distribution in Brazil (spec `004-v0-4-distribution-in-brazil`); the international expansion moves to `v0.5.0` (spec `005-v0-5-international-expansion-and-routing`) (ADR 0042).
- ADR 0053: Perks related to a Niche also go to that Niche channel.

### Added

- **Repository governance & transparency:**
  - `LICENSE` establishing **All Rights Reserved (source-available)** terms
    ([ADR 0002](docs/adr/0002-all-rights-reserved-source-available-license.md)).
  - `SECURITY.md` defining private vulnerability reporting and security scope.
  - `AI-USAGE.md` documenting AI-assisted drafting and owner-led architecture
    and PR review.
  - `CHANGELOG.md` adopting Keep a Changelog and Semantic Versioning.
  - `README.md` with project overview, architecture summary, release roadmap,
    and truthful status badges.
- **Domain vocabulary:**
  - `GLOSSARY.md` defining the English Ubiquitous Language for ingestion,
    classification, pricing, links, compliance, routing, publication, and
    purchasing ([ADR 0009](docs/adr/0009-english-ubiquitous-language-and-uirasu-brand.md)).
- **Mutation testing:** weekly and on-demand `mutmut` workflow
  (`.github/workflows/mutation.yml`) with floors of 70% on `src/uirasu/domain`
  and 50% elsewhere (`scripts/mutation_gate.py`); every undetected mutant is
  listed with its diff in the job summary and a 90-day report artifact (#13).
- **Architecture Decision Records (`docs/adr/0001` – `docs/adr/0057`):**
  - Core boundaries & domain decisions (`0001–0010`): public/private boundary
    and `entry_points`, All Rights Reserved license, permitted sources and
    egress gateway, resale-first hybrid radar, `Promotion` vs. `Possible Price
    Bug` and three-level `Seller Reliability`, `Canonical URL` and self-referral
    guard, cascading `Product Key`, configurable `Niches` and Two-Phase
    Publication, English Ubiquitous Language and Uirasu brand, and the
    `v0.1.0–v0.4.0` incremental roadmap.
  - Technical & milestone decisions (`0011–0041`): `hatchling` + `uv`
    packaging, monthly GitHub DORA metrics script, dataclass core + Pydantic at
    the edges, numbered SQLite migrations via `PRAGMA user_version`, `aiohttp` +
    `protego` egress gateway, benchmark-selected optional local embeddings,
    three-level agentic purchasing with AliExpress Dropshipping API first,
    optional `scikit-learn` + `skops` supervised ML, provider-agnostic async LLM
    enricher, pure-Python model router/cache/budget guard, official Python `mcp`
    SDK over `stdio`, OpenTelemetry `TelemetryPort` with Langfuse/Phoenix
    exporters, Discord webhooks first with gated evolution to Discord bot
    and X API v2, one TOML file per configuration subject, Seller Reliability
    precedence with partially reported metrics, a title-only NicheClassifier
    port, Net Margin percentage on the purchase price, a synchronous price
    history port, a great-deals-only general channel (target prices, price
    bugs, and the community purchase signal), named message parts from the
    Formatter, a per-locale alert text catalog, Sources as a continuous event
    stream, a synchronous Offer Repository, an asynchronous Affiliator, and
    Phase 2 edits that send the whole message, and one entry-point group per
    port for plugins.
  - Distribution in Brazil (`0042–0057`): distribution in Brazil becomes
    `v0.4.0`, more affiliate programs and session-based link generation,
    eligible Telegram channels, Storefront and Tracked Links on a Cloudflare
    Worker, per-channel commission attribution, a private FastAPI dashboard over
    Tailscale, a weighted Offer Score, own Offer Cards, a Buffer publisher,
    Perks in the general and related niche channels, Telegram only for now, an
    Offer Outbox for the sister video project, a TypeScript Worker, Offer Cards
    with Pillow, and `workers.dev` first.
- **Quality pipeline:** GitHub Actions CI (Ruff, `pytest`, coverage, `pip-audit`),
  weekly Dependabot, and SonarQube Cloud with a mandatory quality gate (#9, #10).
- **Pure domain core (`src/uirasu/domain/`, standard library only):**
  - `Money` (`Decimal` + ISO 4217), `Market`, and locale-aware price parsing (#15).
  - `CanonicalUrl` stripping tracking and third-party affiliate parameters, with
    zero-I/O retailer native ID extraction (#16).
  - Cascading `ProductKey`: retailer native ID first, then a deterministic,
    order-insensitive title signature that keeps model and capacity tokens
    apart (`500GB` vs `1TB`, `RTX 4070` vs `RTX 4070 Ti`), with a precedence
    seam for EAN/GTIN keys and curated aliases (#17,
    [ADR 0007](docs/adr/0007-cascading-product-key-and-ean-evolution.md)).
  - `Offer`, `OfferNormalizer` (exact positive price in the market currency, clean
    title, `CanonicalUrl`, `ProductKey`, store, coupon, timezone-aware UTC time),
    and a `Deduplicator` keyed by `(ProductKey, Money)` that drops the same Product
    at the same price inside a time window (late arrivals included) while letting
    price changes and expired windows through; memory is capped by
    `max_entries` and never depends on the offers' own clocks (#18).
- **Seller Reliability (`src/uirasu/domain/seller.py`):** `verified` (first-party
  seller, official store, or the reported metrics meeting their floors),
  `caution` with the reason (a reported metric below its floor; suppresses
  automatic resale alerts), and `unreported` (no seller data, never discarded),
  with per-retailer thresholds from `sellers.toml` (#21, ADR 0005,
  [ADR 0026](docs/adr/0026-seller-reliability-precedence-and-partial-metrics.md)).
- **Routing (`src/uirasu/domain/routing.py`):** `personal` and `third_party`
  Destinations, Routing Rules on `(Market, Niche or *, kind)` built only from
  `routing.toml` where every matching rule applies and a rule can be great-deals
  only (the general channel gets only Great Deals, ADR 0030), the per-Source
  republication policy (sources that did not opt in never reach `third_party`
  Destinations), and the self-referral guard (`personal` Destinations always get
  the Canonical URL and an Affiliator for them raises `SelfReferralError`) (#24,
  ADR 0006, ADR 0010).
- **Curated resale radar (`src/uirasu/domain/resale.py`):** Curated Items matched
  through any of their Product Keys in the same Market, exact `Decimal` Net Margin
  (resale price minus purchase, shipping, and marketplace fees) in Money and as a
  percentage of the purchase price, Resale Opportunities when every configured
  minimum is reached, and automatic alerts suppressed for `caution` sellers (#23,
  ADR 0004, [ADR 0028](docs/adr/0028-net-margin-percentage-of-the-purchase-price.md)).
- **Promotion vs. Possible Price Bug (`src/uirasu/domain/classification.py`):** an
  offer at least the configured percentage below its reference price, or with a
  pricing-error signal (`bug`, `promobug`, `price error`, whole words), is a
  Possible Price Bug: excluded from future baselines, and its alert carries the
  cancellation and physical-receipt warning from the Formatter (#22, #26, ADR
  0005).
- **Niche classification (`src/uirasu/ports/classifier.py`, `src/uirasu/domain/niche.py`):**
  the `NicheClassifier` port and the Stage 1 deterministic rule classifier built
  only from `niches.toml` (whole-word keywords and brands, exclusions that cancel
  their own niche, priority precedence, explicit `uncategorized`) and a sample
  taxonomy of 27 niches (hardware, peripherals, fashion, supplements, collectibles,
  appliances, store campaigns, and more) that assigns a niche to 84.7% of 93,631
  real offers from 90 days (#20, ADR 0008,
  [ADR 0027](docs/adr/0027-niche-classifier-port-takes-the-offer-title.md)).
- **Egress HTTP ports (`src/uirasu/ports/http_client.py`, `v0.2.0`):** asynchronous
  `HttpClient` and `UrlResolver` protocols with validated request/response models
  (status, lowercase headers, body, final URL, redirect chain, latency, cache flag)
  and typed refusals (`SsrfViolationError`, `RobotsDisallowedError`,
  `RateLimitExhaustedError`, `RedirectLimitError`), plus reusable contract checks
  for the future gateway adapter (#34, ADR 0003, ADR 0015).
- **SSRF guard (`src/uirasu/gateway/ssrf.py`, `v0.2.0`):** pure checks that refuse
  private, loopback, link-local, unspecified, multicast, CGNAT, reserved, and
  documentation addresses, IPv6 forms that embed such an IPv4, legacy IPv4 spellings
  (`2130706433`, `0x7f.1`, `127.1`), and `localhost` names; every resolved address
  must be public; a redirect policy validates each hop with a hop limit and loop
  detection (#35, ADR 0003, ADR 0015).
- **Rate limiting and HTTP cache (`src/uirasu/gateway/`, `v0.2.0`):** per-domain token
  buckets with configurable rates, `Retry-After` blocks (delta-seconds and HTTP
  dates), retries only for 429/503 with `Retry-After` and never for 403 or CAPTCHA
  walls, and an in-memory, size-bounded ETag cache that answers `304 Not Modified`
  with the stored body (#36, ADR 0003).
- **Domain sabotage suite (`tests/sabotage/test_domain_sabotage.py`):** thirty-eight
  hand-written "from -> to" defects on Net Margin (float, missing costs, wrong
  percentage base, ignored minimums), Money across currencies, Possible Price
  Bugs (both triggers, the threshold boundary, the warning, the price
  baseline), seller reliability (`caution` alerts, missing data as
  `caution`), and routing (self-referral through the Affiliator, republication
  without opt-in, the general channel without its great-deals gate), each
  planted in an isolated copy of the source tree and caught by the guarding
  tests, with a defect-free control run (#28).
- **GTIN layer in the Product Key (`src/uirasu/domain/gtin.py`):** a valid GS1
  barcode (EAN-13, UPC-A, EAN-8, GTIN-14) now outranks the retailer native ID and
  unifies the same product across stores in its 14-digit form; wrong check digits,
  store-internal and coupon ranges (also as the base of a GTIN-14), magazine ISSNs,
  variable-measure items, and the all-zero number are ignored, so the Offer falls
  back to the native ID or the title (#39, ADR 0007).
- **Egress HTTP Gateway (`src/uirasu/gateway/client.py`, `robots.py`, `metrics.py`,
  `v0.2.0`):** the `aiohttp` adapter of the HttpClient port (ADR 0015). Every request
  and redirect hop passes the SSRF check, `robots.txt` (RFC 9309, parsed by
  `protego`), the per-domain rate limit, and the ETag cache, and leaves one
  structured metrics record without paths or query strings. Names resolve through
  an SSRF-safe resolver; `Retry-After` is honoured with bounded retries and 403 is
  never retried; credentials are dropped on cross-origin redirects; the
  User-Agent cannot be replaced. `EgressUrlResolver` turns shortened links into
  `CanonicalUrl`s. Offline integration tests run the HttpClient and UrlResolver
  contracts against `aiohttp`'s local test server (#37).
- **Per-domain gateway metrics (`src/uirasu/gateway/metrics.py`, `v0.2.0`):**
  `GatewayMetrics.snapshot()` now also reports, per source domain, the running
  count of requests, outcomes, and HTTP status codes, so a source that starts
  answering `403` or `429` is visible and can be dropped instead of worked around
  (ADR 0003). At most `max_domains` domains are named; later ones share the
  `(other)` bucket, so memory stays bounded (#108).
- **Price history port (`src/uirasu/ports/price_history.py`, `v0.2.0`):** the
  `PriceHistoryRepository` protocol (Discovered Product upsert, price observations
  that keep their currency and baseline-exclusion flag, recorded idempotently, and
  clean baseline queries that never return Possible Price Bugs or other currencies),
  an in-memory
  reference implementation, and reusable contract checks for the SQLite adapter
  (#30, ADR 0004, ADR 0005, ADR 0014).
- **Great Deal policy (`src/uirasu/domain/great_deal.py`):** decides which
  Offers reach great-deals-only Routing Rules (the general channel): a listed
  product at or below its target price, a Possible Price Bug, or the community
  signal (enough purchase comments within minutes of the source post, negations
  ignored within a clause). Targets and, optionally, the purchase words and
  thresholds come from the new `[great_deals]` section of `routing.toml`; seven
  more sabotage defects guard the thresholds and the window (#106, ADR 0030).
- **Core ports (`src/uirasu/ports/`):** `Source` as a continuous stream of
  events (new posts and new comments, ADR 0033), `Publisher` with Phase 1
  `publish` and Phase 2 `edit` of the whole `AlertMessage` of named parts (ADR
  0031, ADR 0036), the asynchronous `Affiliator` with `publishable_link`, which
  never calls it for a personal Destination (ADR 0035), and the synchronous
  `OfferRepository` of posts and their publications with an in-memory adapter
  (ADR 0034). `link_for` now takes a ready `AffiliateLink`. Reusable contract
  checks run against in-memory doubles (#25).
- **Formatter (`src/uirasu/formatting/`):** turns an Offer into the named parts
  of an `AlertMessage` (ADR 0031) from a text catalog per locale, `pt-BR` first
  (ADR 0032): price in the market format, coupon, niche tag, the Seller
  Reliability note (a neutral reminder for `unreported`), the cancellation and
  physical-receipt warnings of a Possible Price Bug, the physical-receipt
  reminder and Net Margin of a Resale Opportunity, and Phase 2 enrichment or an
  ended offer as the whole new message (ADR 0036). The domain no longer holds
  user-facing text (#26).
- **Offline demo and plugins (`python -m uirasu.demo`, `src/uirasu/plugins.py`,
  `src/uirasu/app/engine.py`):** the Engine runs one Source event through the
  whole pipeline (normalize, store, dedup, classify, niche, seller, resale radar,
  Great Deal, route, `publishable_link`, format, publish, record) and edits
  every publication of a post in Phase 2. `ExampleSource`, `TerminalPublisher`,
  and the offline `ExampleAffiliator` (a `tag=demo-20` link, so the demo shows
  public links affiliated and the personal radar clean) are registered as
  `entry_points` plugins (one group per port, ADR 0037), and
  `SourcePost` carries the seller data a Source knows (#27).
- **Resilient runner and container (`python -m uirasu run`, `Dockerfile`,
  `compose.yaml`):** reads every Source whose `sources.toml` entry names a plugin;
  a malformed post is logged as a structured error and skipped; transient
  network failures when publishing or editing are retried (3 attempts in all,
  at-least-once delivery) and gateway refusals never are; when retries run out
  the failure is logged and the batch goes on, and a replayed post publishes
  only what is missing; other errors are logged with their traceback and
  raised; live Sources restart after transient failures. Logs are JSON with
  secrets redacted (secret-looking fields and pairs, bearer and basic
  credentials, bot tokens also inside URLs, webhook tokens, API keys, URL
  passwords, and secret query parameters). A multi-stage, non-root image with
  digest-pinned bases runs the offline sample with no network, checked in CI
  (#57).
- **SQLite persistence (`src/uirasu/adapters/sqlite_repository.py`,
  `sqlite_migrations.py`, `migrations/0001_initial.sql`, `v0.2.0`):** forward-only
  migrations applied with `PRAGMA user_version`, each in one explicit transaction
  (ADR 0014); the price history (Discovered Products and observations, baselines
  that exclude Possible Price Bugs and never mix currencies, in SQL), the Offer
  Repository, and a Deduplicator that decides exactly like the domain one but
  survives restarts and is pruned as posts arrive. The Offer Repository marks
  admitted posts, so a replay after a failure or a restart finishes their price
  and missing publications while duplicates stay skipped. The Engine records
  every admitted Offer's product and price, and `python -m uirasu run --database
  FILE` keeps state across runs (#31).
- **Historical price anomaly detection (`src/uirasu/domain/anomaly.py`,
  `v0.2.0`):** flags an Offer priced at least `min_drop_percent` below the clean
  historical median of its Product (earlier observations in its currency, never
  a Possible Price Bug), abstains below `min_samples`, and keeps the anomaly
  without an automatic alert for `caution` sellers; exact `Decimal` and
  `Fraction` arithmetic (#32, ADR 0004).
- **Hybrid resale radar (`v0.2.0`):** Offers of Curated Items keep the Net
  Margin path; Offers of uncurated products are checked against the clean median
  of their own price history in SQLite (anomaly detection), with
  `min_drop_percent`, `min_samples`, and `lookback_days` in a new optional
  `[anomaly]` section of `curated.toml`. A Price Anomaly reaches the resale radar
  with its drop and median, the physical-receipt reminder, and no automatic alert
  for `caution` sellers. A Possible Price Bug keeps its own alert instead of an
  anomaly, and a curated resale alert for an Offer that is also a price bug
  carries the cancellation warning (#33, ADR 0004).
- **RSS/Atom feed Source (`src/uirasu/sources/`, plugin `rss`):** polls a
  permitted public feed through the Egress HTTP Gateway (robots.txt, per-domain
  rate limits, ETag `304` answered from the cache), and turns each new RSS 2.0
  item or Atom entry into a post, oldest first, skipping items older than
  `max_age_hours`. Feeds are parsed with the standard library after `expat`
  refuses any DTD or entity declaration, closing XXE and entity expansion
  (ADR 0039). The plugin reads its own `feeds.toml`, found through
  `UIRASU_FEEDS` (ADR 0040). A price comes from the feed's `price_field`, or
  from a title with exactly one price that is not an installment, a discount
  amount, or a unit price; every skipped item is logged once with its whole
  title and the reason (ADR 0041). Gateway refusals (robots.txt, internal
  addresses, redirect loops) and unreadable feeds are logged and the next poll
  tries again; a network failure ends the stream for the runner to restart.
  Only feeds of the Engine's Market (Brazil) are published until #47/#48 (#49).
- **TOML configuration (`src/uirasu/config/`, `config/examples/`):** one file per
  subject (`niches`, `sellers`, `curated`, `routing`, `sources`, `classification`) read with `tomllib`
  and validated with Pydantic v2 at the edge; unknown keys, float amounts, unknown
  markets or product keys, and routing rules that name undeclared destinations or
  niches stop loading with the file and key in the message (#19,
  [ADR 0025](docs/adr/0025-one-toml-file-per-configuration-subject.md)).
- **Specifications, plans, and vertical-slice tasks (`specs/`):**
  - `specs/001-v0-1-domain-core-and-quality-pipeline/` (`v0.1.0`)
  - `specs/002-v0-2-price-history-anomaly-egress-gateway/` (`v0.2.0`)
  - `specs/003-v0-3-official-apis-ai-ml-and-affiliates/` (`v0.3.0`)
  - `specs/004-v0-4-distribution-in-brazil/` (`v0.4.0`)
  - `specs/005-v0-5-international-expansion-and-routing/` (`v0.5.0`)

### Fixed

- **The demo works from an installed package:** the sample configuration ships
  inside the wheel (`uirasu/examples`), and `python -m uirasu.demo` uses it when
  the repository's `config/examples` is not there, so the zero-credential demo
  runs after `pip install` too.
- **Post state survives restarts (`v0.2.0`):** the Engine kept each post's seller
  data, comments, and published alerts only in memory, so with `--database` a
  restart dropped later comments as "comments on a skipped post" (the community
  signal never reached the general channel) and a Phase 2 edit raised `KeyError`.
  The Offer Repository now stores the seller with the post, its comments, and the
  alert of each publication (SQLite migration `0002`); a version-1 database
  upgrades without losing rows, and its earlier posts and publications, stored
  without seller data or alerts, count as an `unreported` seller and are edited
  as their classification (#118, ADR 0038).
- **Engine notes reach the logs:** every decision that published nothing
  (replayed posts, duplicates, alerts suppressed for a `caution` seller,
  comments on unknown or skipped posts, publications not edited) is now logged
  by `uirasu.engine` with the text in a `note` field, so `python -m uirasu run`
  shows it in its JSON logs; `Engine.notes` keeps only the latest 1000 (#121).

[Unreleased]: https://github.com/p-magno/uirasu/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/p-magno/uirasu/releases/tag/v0.1.0
