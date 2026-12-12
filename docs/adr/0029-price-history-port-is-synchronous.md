# 0029. The Price History Port Is Synchronous

- **Date:** 2026-12-12
- **Status:** Accepted
- **Decides:** #30

## Context

`PriceHistoryRepository` (#30) records clean price observations and **Discovered Products** for the historical anomaly radar (ADR 0004). The HTTP ports are asynchronous because network calls wait on remote servers (ADR 0015); the history is kept in a local SQLite file (ADR 0014).

## Decision

`PriceHistoryRepository` is a synchronous `Protocol`: `upsert_product`, `get_product`, `record`, and `clean_observations` return their results directly, without `await`. The SQLite adapter (#31) runs in the same process.

**User rationale:** The owner chose a synchronous port (g1) over an asynchronous one (g2) because the history lives in a local SQLite file that answers in milliseconds, which keeps the code that records and reads prices simple to write and to test. Moving the history to a database on the network is the moment to change the port.

## Considered Options

- **Asynchronous port (`async def`):** ready for a remote database, but every caller and test of the history would carry `await` and an event loop from now on, for a file that answers locally.

## Consequences

- Domain code and tests call the history directly.
- An asynchronous caller (the runner) may call it inline, or move a slow query to a thread when one appears.
- A remote history store would need a new port version and adapter.
