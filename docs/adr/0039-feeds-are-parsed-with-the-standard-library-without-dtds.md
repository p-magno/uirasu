# 0039. Feeds Are Parsed With the Standard Library, Without DTDs

- **Date:** 2026-12-12
- **Status:** Accepted
- **Decides:** #49

## Context

The RSS/Atom Source (#49) reads XML from public feeds through the Egress HTTP Gateway (ADR 0015). A malicious feed can use a DTD for two attacks: **external entities** (XXE), which make a parser read local files or reach internal addresses, and **entity expansion** ("billion laughs"), where a few kilobytes of nested entities become gigabytes in memory. Deal feeds never need a DTD.

## Decision

Feeds are parsed with the standard library: `xml.parsers.expat` first checks the document and refuses it if it declares a DTD (`<!DOCTYPE`) or any entity, in every encoding expat reads (a feed in an encoding it cannot read, such as `shift_jis`, is refused as unreadable); only then `xml.etree.ElementTree` builds the tree. The Source maps RSS 2.0 and Atom 1.0 itself. The gateway's `max_body_bytes` caps the size of a feed.

**User rationale:** The owner chose the standard library (A) so reading feeds adds no dependency, as with the HTTP stack and the migrations he chose before (ADR 0014); refusing every DTD closes both attacks on any Python version.

## Considered Options

- **`defusedxml`:** the same protection, ready-made, but its last stable release is from 03/2021 (0.8 in release candidate since 09/2023), and it is one more dependency for what the refusal above already does.
- **`feedparser`:** understands every feed dialect and repairs broken feeds, but it is a larger dependency (with `feedparser-sgmllib`), returns a loose dictionary, and can download URLs by itself, which would skip the gateway.
- **`lxml`:** fast, with XPath, but a heavy compiled dependency that needs extra settings to be safe (`resolve_entities=False`, `no_network=True`).

## Consequences

- A malformed feed is an error: it is logged and the Source tries again at its next poll, without repairing it.
- Only RSS 2.0 and Atom 1.0 are understood; another root element is refused.
