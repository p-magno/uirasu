# 0047. Private FastAPI Dashboard over Tailscale

- **Date:** 2026-12-12
- **Status:** Accepted

## Context

Clicks live in the Worker's D1 (ADR 0045) and commissions in the engine's SQLite on the PC (ADR 0046). The numbers are private, and the owner wants to see them from the Mac and the phone.

## Decision

The dashboard is a small FastAPI application on the owner's PC with server-rendered HTML following the project design system, reachable only through the owner's Tailscale network (Mac and phone). It reads the local SQLite store and pulls click counts from the Worker's D1 (ADR 0045).

**User rationale:** The owner chose the same stack as his Mesa server so the dashboard reuses what he knows, keeps commission data off the public internet, follows its own design system and makes a credible portfolio piece. Datasette and Streamlit would look generic and add heavy dependencies, a cloud dashboard would put commission data online behind a login he must secure, and an hourly static report would have no filters.

## Considered Options

- **Datasette over SQLite:** almost no code, generic look.
- **Streamlit:** fast in Python, heavy dependency, hard to test.
- **Dashboard on the Cloudflare Worker with login:** reachable anywhere, commission data in the cloud.
- **Hourly static HTML report:** no server, no interaction.

## Consequences

- The dashboard is available only while the PC is on.
- FastAPI becomes a dependency of an optional extra, not of the core.
