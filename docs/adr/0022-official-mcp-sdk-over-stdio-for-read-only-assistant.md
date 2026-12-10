# 0022. Official Python `mcp` SDK over `stdio` for the Read-Only Deal Assistant

- **Date:** 2026-12-10
- **Status:** Accepted
- **Decides:** #54

## Context

`v0.3.0` exposes a read-only Model Context Protocol (MCP) server (`src/uirasu/mcp/server.py`) over `PriceHistoryRepository` with three strictly typed tools (`search_offers`, `get_price_history`, `check_resale_margin`) and a bounded tool-calling Q&A assistant (`DealAssistant`) grounded exclusively in recorded price history (#59). `v0.4.0` packages that MCP server alongside an agent `SKILL.md` (`uirasu-deals`) into an installable least-privilege plugin bundle for Orca, Claude, and Antigravity (#62).

Per ADR 0013, domain queries, historical baseline calculations, and **Net Margin** logic belong in pure domain/application services, while protocol and schema validation stay at the adapter edge. Because stored **Offer** titles originate from external **Sources**, the MCP boundary must expose strictly read-only capabilities so prompt-injection payloads cannot trigger writes, purchases, or publications. An MCP SDK and transport strategy had to be chosen.

## Decision

1. **Official Python `mcp` SDK as a thin adapter** (#59, #62). Implement `src/uirasu/mcp/server.py` using the official Anthropic/Model Context Protocol Python `mcp` SDK, declaring `search_offers`, `get_price_history`, and `check_resale_margin` with explicit typed JSON Schemas.
2. **`stdio` transport first, optional Streamable HTTP later.** Ship `v0.3.0` and the `v0.4.0` plugin entrypoint over `stdio` for local desktop and CLI agent clients (Orca, Claude, Antigravity) with zero open listening ports by default. Streamable HTTP may be enabled later as an optional transport without modifying tool contracts or domain services.
3. **Pure domain services underneath and optional extra `uirasu[mcp]`.** Keep **Offer** search, historical min/median aggregation, and **Net Margin** calculations in pure domain/application services behind `PriceHistoryRepository`, leaving the MCP layer as a thin protocol adapter. Package the `mcp` dependency in an optional extra (`uirasu[mcp]`, matching ADRs 0016 and 0019) so the base package and core tests remain free of MCP dependencies.
4. **Strictly read-only least-privilege boundary.** Expose zero write, purchase, or publication tools over MCP. `DealAssistant` enforces bounded `max_steps`, per-call timeouts, explicit "no history" responses instead of invented prices, and prompt-injection isolation for stored **Offer** titles (#59).

**User rationale:** The owner chose the official Python `mcp` SDK over `stdio` (with optional Streamable HTTP later), keeping all business logic in pure domain services behind a thin MCP adapter. Reasons over the other options: the reference SDK tracks canonical MCP specification compliance and delivers the widest client compatibility across Orca, Claude, and Antigravity for both the `v0.3.0` assistant and the `v0.4.0` plugin bundle, while isolating business logic in pure domain services limits the blast radius of SDK version churn and teaches standard MCP tool contracts directly. Standalone `FastMCP` adds an extra wrapper layer on top of the official SDK with little benefit once domain logic is already decoupled; hand-written JSON-RPC 2.0 over `stdio` avoids an external package at the cost of reimplementing protocol lifecycle, capability negotiation, and schema plumbing with ongoing risk of spec drift.

## Considered Options

- **`FastMCP` (high-level decorator wrapper):** Minimal boilerplate decorators for generating tool JSON Schemas quickly, but adds an extra abstraction layer over the official SDK without simplifying the thin adapter boundary.
- **Custom JSON-RPC 2.0 over `stdio` (standard library only):** Zero external dependencies and full visibility into wire framing, but reimplements MCP lifecycle and capability negotiation and risks drifting from client expectations as the spec evolves.

## Consequences

- `mcp` lives in an optional `[mcp]` install extra tested alongside the base install; base installs and core domain tests never import it (ADR 0013, ADR 0016, ADR 0019).
- Pinning compatible `mcp` minor versions and keeping `server.py` thin contains protocol evolution churn to one adapter file.
- Defaulting to `stdio` opens no network socket locally; any future Streamable HTTP opt-in must add explicit loopback or authentication controls.
- Assistant and plugin tests (`tests/test_mcp_assistant.py` in #59 and `tests/test_plugin_bundle.py` in #62) run 100% offline against fixture `PriceHistoryRepository` data, verifying `list_tools()` JSON Schemas, read-only permissions, bounded loops, and prompt-injection safety.
