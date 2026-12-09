# 0001. Public-Private Repository Boundary, Entry Points, and Local Agent Rules

- **Date:** 2026-12-09
- **Status:** Accepted

## Context

Uirasu serves two simultaneous goals: acting as a clean, public software engineering portfolio project built incrementally issue by issue, and running a real personal deal-monitoring and resale operation whose channel lists, credentials, historical databases, and personal resale watchlists must remain private. Earlier prototype code (collector and forwarder) was built inside a private sources repository on 2026-12-07 and 2026-12-08.

We also needed to decide how the private repository plugs into the public engine, which configuration format stores rules (niches, seller thresholds, curated resale items, routing), and whether personal agent instructions (`AGENTS.md` / `CLAUDE.md`) should be versioned in the public repository.

## Decision

1. **Strict public/private separation:** The public repository (`uirasu`) contains only the pure domain model, ports, generic example adapters (`ExampleSource`, `TerminalPublisher`), training/evaluation pipelines with synthetic sample data, tests, quality pipeline, `GLOSSARY.md`, ADRs, `AI-USAGE.md`, and `SECURITY.md`. All private channel lists, sessions, API credentials, collected real-world offer history, personal resale watchlists, and models trained on private data live exclusively in the separate private sources repository.
2. **Plugin integration via Python `entry_points`:** `uirasu` is packaged as a standard installable Python package. The private repository installs `uirasu` and registers its private adapters (such as Telegram listeners and publishers) through Python `entry_points` in `pyproject.toml`, so the public codebase never references or knows about the private repository.
3. **External configuration in TOML:** Domain rules (niches, routing rules, seller thresholds, sample curated items) are loaded from TOML files using Python 3.11+'s built-in `tomllib`, avoiding external parser dependencies and allowing inline comments (`#`) to document pricing and filtering rationale.
4. **Local-only agent rules:** `AGENTS.md` and `CLAUDE.md` stay strictly local via `.git/info/exclude` and are never committed to the public repository. AI usage transparency in the public repository is handled through `AI-USAGE.md`.

**User rationale:** Keep personal workflow conventions and local paths completely out of the public git history, while using standard Python plugin discovery and zero-dependency commented configuration so the engine remains cleanly decoupled from private sources.

## Considered Options

- **Agent instructions in the public repository:**
  - *Two-tier (`AGENTS.md` sanitized in public repo + personal rules local):* Rejected by the user to avoid any leakage of personal setup and keep repository conventions separate from personal agent prompts.
  - *Full personal `AGENTS.md` committed publicly:* Rejected because it exposes personal machine paths and private workflow references.
- **Configuration formats:**
  - *JSON:* Rejected because it lacks comments (`#`) needed to explain niche exclusions and target prices.
  - *YAML:* Rejected because it introduces an external dependency (`PyYAML`) and well-known implicit-typing pitfalls.

## Consequences

- The public repository can be cloned and run locally out of the box using sample TOML files and example adapters with zero credentials.
- Any large personal watchlist that outgrows hand-edited TOML can later be backed by a private SQLite adapter implementing the same domain port without changing core logic.
- Contributors or local environments that want custom agent instructions configure them outside git tracking.
