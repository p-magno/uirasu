# 0026. Seller Reliability: Precedence and Partially Reported Metrics

- **Date:** 2026-12-11
- **Status:** Accepted
- **Decides:** #21 (rules ADR 0005 left open)

## Context

ADR 0005 defines three **Seller Reliability** levels: `verified` (first-party retailer, or structured seller metrics meeting the minimum rating, sales-volume, and/or official-store thresholds), `caution` (metrics present and below the configured thresholds; suppresses automatic resale alerts), and `unreported` (no seller metadata). Implementing #21 surfaced three cases it does not settle:

- (a) an official store whose rating or sales fall below the floors;
- (b) a first-party seller (the retailer itself) with bad metrics;
- (c) a Source that reports only some of the metrics that have floors (for example a rating but no sales count).

## Decision

1. **(a1) The official-store badge wins:** when the retailer's floors accept official stores (`official_store_is_verified`, default true in `sellers.toml`), an official store is `verified` even if its reported metrics are below the floors.
2. **(b1) The retailer itself wins:** a first-party seller is `verified` regardless of its metrics, as ADR 0005 already states.
3. **(c3) Missing metrics are skipped:** only the metrics the Source reported are checked against their floors. All of them at or above their floors is `verified`; any of them below is `caution` with the reason. When none of the reported metrics has a configured floor, the seller is `unreported` with the reminder to check it.

Order of evaluation: first-party seller, official store, reported metrics against their floors.

**User rationale:** On 2026-12-11 the owner chose a1, b1, and c3 among the options presented (for (a): badge wins or bad metrics win; for (b): retailer wins or bad metrics win; for (c): caution, unreported, or verified by the reported metrics), without stating a reason. The reason below was inferred by the assistant and can be corrected by the owner: in a resale-first engine (ADR 0004) a suppressed alert is a lost deal, so the platform's own vetting (official stores, the retailer itself) is trusted, and a seller is only held back by evidence that something is bad (a reported metric below its floor), never by data the Source simply did not send, the same principle ADR 0005 applies to Telegram posts without seller data.

## Considered Options

- **(a2) Bad metrics win over the badge:** safer against poorly rated official stores, but would hold back alerts that the platform's own vetting already covers.
- **(b2) Bad metrics win over the retailer itself:** contradicts ADR 0005, and a retailer's own listing rarely has meaningful seller metrics.
- **(c1) A missing metric means caution:** never verifies an incompletely described seller, but suppresses many alerts from Sources that report only a rating.
- **(c2) A missing metric means unreported:** keeps the alert with a reminder, but never verifies a seller with partial data even when what was reported is good.

## Consequences

- An official store or the retailer itself always gets automatic resale alerts; a poorly rated official store is not flagged by Seller Reliability.
- Sellers described by a single good metric are `verified`; the reason names the metrics that were checked (`the reported seller metrics meet their floors (rating)`).
- Changing any of the three rules later is a local change in `src/uirasu/domain/seller.py` and its tests.
