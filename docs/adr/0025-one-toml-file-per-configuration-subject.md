# 0025. One TOML File per Configuration Subject

- **Date:** 2026-12-11
- **Status:** Accepted
- **Decides:** #19

## Context

ADR 0001 stores the engine's rules in TOML read by the standard-library `tomllib`, and ADR 0013 validates the parsed values with Pydantic v2 inside the loader adapter. Five subjects need configuration in `v0.1.0`: **Niches** (ADR 0008), per-retailer **Seller Reliability** floors (ADR 0005), **Curated Items** (ADR 0004), **Destinations** and **Routing Rules** (ADR 0006, ADR 0010), and the per-**Source** republication policy (ADR 0006). Part of that configuration is personal (the owner's **Curated Items** and **Destinations**) and must live only in the private repository (ADR 0001), while the public repository ships synthetic examples. Nothing had decided how the subjects are laid out on disk.

## Decision

1. **One file per subject in one directory:** `niches.toml`, `sellers.toml`, `curated.toml`, `routing.toml`, and `sources.toml`. The engine receives the directory; the public repository ships synthetic examples in `config/examples/`.
2. **All five files are required.** A missing file, a TOML syntax error, a missing or unknown key, or a wrong value stops loading with an error that names the file and the key (or line).
3. **Cross-file references are checked at load time:** a **Routing Rule** may only name **Destinations** declared in `routing.toml` and **Niches** declared in `niches.toml` (or `*` for any niche).
4. **Money stays exact:** monetary amounts and percentages are written as strings (`"450.00"`) and become `Decimal`; TOML floats are refused because they are binary floating point.

**User rationale:** The owner chose one file per subject over a single file and over a main file that includes others, without stating a reason; the reason below was inferred by the assistant from the options presented on 2026-12-11 and can be corrected by the owner: the private repository can replace only the personal files (`curated.toml`, `routing.toml`) while keeping the public examples for the rest, so personal data never mixes with the public configuration; it is also the layout the `v0.1.0` plan already described, and it needs no invented include mechanism, since TOML has none.

## Considered Options

- **A single `uirasu.toml` with one section per subject:** One path and all references in one file, but personal and public configuration would share a file and the file grows with every **Curated Item**.
- **A main file that includes the others:** Flexible splitting, but TOML has no include mechanism, so the engine would need its own rules for it: more code and more ways to fail.

## Consequences

- The loader validates references across files, so a renamed niche or destination fails at startup instead of silently dropping offers.
- Later issues (#20 to #24) turn the validated configuration into domain objects; each may add keys to its own file without touching the others.
- Undoing this is cheap: merging the files into one is a mechanical change to the loader and the examples.

## Amendments

- **2026-12-11 (#22):** a sixth subject, `classification.toml`, holds the Possible Price Bug triggers of ADR 0005 (extreme-discount percentage and pricing-error signals), and like the other files it is required. The owner chose this (f1) over an optional `classification.toml` with default values (f2) and a `[price_bug]` section inside `curated.toml` (f3), without stating a reason; inferred by the assistant, to be corrected by the owner: it keeps decision 1 (one file per subject) and the fail-fast rule, so a misnamed file never lets the engine run silently on defaults, and the v0.2.0 reference (price history) has nothing to do with Curated Items.
