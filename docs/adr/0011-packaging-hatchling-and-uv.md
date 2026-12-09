# 0011. Packaging with Hatchling and Dependency Management with uv

- **Date:** 2026-12-09
- **Status:** Accepted
- **Decides:** #1

## Context

ADR 0001 makes `uirasu` a standard installable Python package that the private sources repository installs and extends through `entry_points`. The quality pipeline needs reproducible installs (the same versions on the owner's Mac, the Windows PC and CI), fast CI runs and a dependency audit gate. No build backend or installer had been chosen.

## Decision

1. **Build backend:** `hatchling`, with PEP 621 metadata in `pyproject.toml`, a `src/` layout (`src/uirasu/`) and plugin groups declared under `[project.entry-points]`. Optional dependency groups (extras) use standard `[project.optional-dependencies]`.
2. **Environments and lockfile:** `uv` creates the virtual environment and resolves dependencies. `uv.lock` is committed. Developers run `uv sync`; CI runs `uv sync --locked`, which fails when `uv.lock` no longer matches `pyproject.toml`.
3. **Consumers stay tool-agnostic:** because the metadata is plain PEP 621, the private repository (and anyone else) can install `uirasu` with plain `pip`; `uv` is only required to work on this repository.

**User rationale:** The owner wanted a modern, reproducible workflow (locked, hashed installs and fast CI) without adding a third tool just for locking, as `setuptools` or `flit-core` would need with `pip-tools`, and without the heavier, all-in-one setup of Poetry. Over `uv_build`, the more mature Hatchling keeps the two halves (build and install) independent, so either can be swapped cheaply. In every case the metadata stays plain PEP 621, so the private repository installs `uirasu` with `pip`.

## Considered Options

Options presented in the decision round of 2026-12-09 (the issue's list plus other viable options):

- **`uv_build` + `uv` (uv for both halves):** One tool fewer, but a younger and stricter backend, and both packaging halves tied to a single vendor.
- **`setuptools` + `pip` (+ `pip-tools` for locking):** Nothing new to install, but slower CI and a third tool plus manual regeneration for the lockfile.
- **`flit-core` + `pip`:** Minimal backend, but no locking of its own and no room for build hooks.
- **`poetry-core` + Poetry (PDM is similar):** All-in-one, but slower and heavier to configure in CI; medium cost to undo.

## Consequences

- CI installs `uv` with one setup step; contributors without `uv` can still run `pip install -e .`.
- Dependabot tracks `uv.lock` through its `uv` ecosystem; the dependency audit (`pip-audit`) runs against the exported, pinned requirements.
- Switching backend or installer later is a small, local change (about 15 lines of `pyproject.toml` and CI).
