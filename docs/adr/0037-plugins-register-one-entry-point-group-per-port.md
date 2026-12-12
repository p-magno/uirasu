# 0037. Plugins Register One Entry-Point Group per Port

- **Date:** 2026-12-12
- **Status:** Accepted
- **Decides:** #27

## Context

The private repository installs the public engine and registers its own adapters (a Telegram Source, a Discord Publisher) through Python `entry_points` (ADR 0001). The engine must find and build them without knowing anything private.

## Decision

There is one entry-point group per port: `uirasu.sources`, `uirasu.publishers`, and `uirasu.affiliators`. Each entry point names a factory:

- a **Source** factory receives the Source id from `sources.toml` and returns a `Source`;
- a **Publisher** or **Affiliator** factory takes no arguments and returns the adapter.

Each factory reads its own private configuration (environment variables, its own files). The public TOML only names the plugin (`publisher = "discord"`), so channels and secrets never pass through the engine. The engine checks that each factory returns an object that satisfies its port.

**User rationale:** The owner chose one group per port (o1) over factories that receive a TOML section (o2) and a single registration function (o3) so the public configuration only names plugins while each private adapter keeps its channels and secrets to itself, and the engine can list what is installed without running plugin code.

## Considered Options

- **Factories receive a section of the uirasu TOML:** one place for every option, but the public configuration would carry private data (channels, tokens) or references to it.
- **One `uirasu.plugins` entry point with `register(registry)`:** flexible, but the engine only learns what exists by running plugin code, and one broken adapter breaks the whole registration.

## Consequences

- The built-in offline adapters (`example` Source, `terminal` Publisher) are registered the same way in `pyproject.toml`.
- A missing plugin or a factory that returns the wrong type is an error naming the group and the plugin.
