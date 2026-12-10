# 0013. Standard-Library Dataclasses in the Core, Pydantic Only at the Edges

- **Date:** 2026-12-09
- **Status:** Accepted
- **Decides:** #52

## Context

`v0.1.0` introduces typed domain models (`Offer`, `Money`, `Market`) that must reject malformed data (negative prices, non-ISO 4217 currencies, invalid URLs). In `v0.3.0` the same shapes validate LLM structured output. ADR 0001 rejected YAML specifically to avoid an external dependency, and ADR 0010 asks for a pure, zero-I/O core. At the same time, Pydantic is the de facto validation tool of Python AI stacks and appears in most AI job descriptions.

## Decision

1. **Core:** the domain package uses frozen standard-library `dataclasses`, with invariants checked in `__post_init__`. The core imports no third-party library.
2. **Edges:** Pydantic v2 is used only in adapters where external data enters (TOML configuration loader, source adapters, and LLM structured output in `v0.3.0`). Adapters validate the incoming data with Pydantic models and convert them into domain dataclasses.
3. **Schemas:** JSON Schema for LLM structured output is generated from the adapter-side Pydantic models.

**User rationale:** Issue #52 listed four options and left the recommendation open. In the decision round of 2026-12-09 a fifth, hybrid option was presented, and the owner chose it because it serves both of his goals at once: a core without external libraries (the same reason behind ADR 0001 and his choice in ADR 0014) and Pydantic in the portfolio exactly where Python AI stacks use it, at the boundary with external data and LLM output. Pydantic everywhere would couple every module to a library and be costly to undo; dataclasses with hand-written JSON Schema files validated by `jsonschema` would give up the market-relevant tool; `msgspec` and `attrs` + `cattrs` are less known in AI tooling.

**Runtime dependency from `v0.1.0` (confirmed 2026-12-10):** told that the TOML loader adapter makes `pydantic` a runtime dependency already in `v0.1.0`, the owner kept it there instead of deferring Pydantic to `v0.3.0`. Inferred reason: he wants the project complete as soon as possible, and deferring would mean hand-writing configuration validation in `v0.1.0` only to replace it two releases later; with Pydantic in the loader, a configuration error points to the exact field from the first public release.

## Considered Options

- **Pydantic everywhere:** Simplest and most market-aligned, but the core would depend on an external library, domain rules would mix with format validation, and undoing it would touch every module.
- **Dataclasses + `jsonschema` at the edges:** Pure core, but more hand-written validation and schemas.
- **`msgspec`:** Fast and small, but less known and not accepted directly by LLM SDKs.
- **`attrs` + `cattrs`:** Mature and flexible, but two libraries and rarely used in AI tooling.

## Consequences

- Each externally fed shape exists twice (domain dataclass and adapter model), and every conversion needs tests.
- A test fails if the domain package imports Pydantic, keeping the boundary explicit.
- Replacing Pydantic later only touches adapters.
- Parsing stays with the standard-library `tomllib` (ADR 0001); Pydantic only validates the parsed values. Because the TOML loader is an adapter shipped in `v0.1.0`, `pydantic` is a runtime dependency of the package from `v0.1.0`, while the domain core itself remains dependency-free.
