# Releasing

A release is a published GitHub Release built from a `vX.Y.Z` tag on `main`; each one counts as a deployment in the [DORA metrics](metrics/dora.md) ([ADR 0012](adr/0012-monthly-dora-metrics-from-github.md)). Versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html) and the [CHANGELOG](changelog.md) follows Keep a Changelog.

## Steps

1. **Prepare, in a pull request:** set `__version__` in `src/uirasu/__init__.py` and `version` in `src/uirasu/plugin/bundle/.claude-plugin/plugin.json` to `X.Y.Z` (the tests fail if they differ); in `CHANGELOG.md`, move the `[Unreleased]` entries under `## [X.Y.Z] - YYYY-MM-DD`, start a new empty `[Unreleased]`, and update the links at the bottom (`[Unreleased]` compares `vX.Y.Z...HEAD`, `[X.Y.Z]` points to its release).
2. **Merge it** once the required checks pass.
3. **Tag the merge commit and push the tag:**

    ```bash
    git switch main && git pull
    git tag -a vX.Y.Z -m "uirasu vX.Y.Z"
    git push origin vX.Y.Z
    ```

4. **The release workflow does the rest** (`.github/workflows/release.yml`): it refuses a tag whose commit is not on `main` or that does not name the package version, writes the notes from that version's CHANGELOG section, builds the wheel and the sdist, installs the wheel in a clean environment and runs the offline demo, and only then publishes the release with both files and their SHA-256 checksums.

## Rehearsal

Run the workflow by hand (**Actions → Release → Run workflow**) with an existing tag: every check runs, and the notes appear in the run summary, but nothing is published.

`v0.1.0` was published by hand before this workflow existed; the steps above apply from `v0.2.0` on.
