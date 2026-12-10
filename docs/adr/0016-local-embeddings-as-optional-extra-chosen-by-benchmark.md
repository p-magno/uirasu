# 0016. Local Embeddings as an Optional Extra, Stored in SQLite, Model Chosen by Benchmark

- **Date:** 2026-12-10
- **Status:** Accepted
- **Decides:** #53

## Context

`v0.2.0` must recognize the same **Offer** posted with a rewritten title and no native store ID ("PS5 Slim 1TB" vs. "Console Playstation 5 slim 1 tera"). Titles are turned into embeddings and compared by cosine similarity; a rule guard on capacity and model tokens blocks merges that embeddings alone get wrong (`500GB` vs. `1TB`, base vs. `Ti`). About a thousand posts a day arrive, so a CPU handles the load. Two choices were open: where embeddings are computed and stored, and with which library and model.

`sentence-transformers` is the best-known library for this and supports fine-tuning, but it pulls PyTorch, `transformers`, `scikit-learn` and `scipy`. On Linux the default PyTorch wheel also pulls about 2 GB of NVIDIA packages unless the CPU-only index is used. No other planned component needs PyTorch: the niche classifier recommendation is `scikit-learn` (#5) and the LLM is reached through an API (#6).

## Decision

1. **Computed locally, stored in the existing SQLite file**, behind the `VectorIndex` port, so a later move to PostgreSQL with `pgvector` only replaces the adapter. Vectors live in an ordinary table (`BLOB` column plus **Market**, model name and timestamp) created by the regular migrations of ADR 0014, so the base install never needs a SQLite extension and the migration sequence stays linear. With the extra installed, the adapter loads `sqlite-vec` at runtime only to compute distances over the rows already filtered by **Market** and time window; if the Python build cannot load SQLite extensions (`enable_load_extension`), it behaves as if the extra were missing.
2. **`sentence-transformers` as an optional extra.** It and `sqlite-vec` are installed only with `uirasu[embeddings]`. The core and the base package never import them; when the extra is missing, deduplication falls back to the deterministic **Product Key** cascade and says so in the logs.
3. **CPU at runtime, GPU only for fine-tuning.** Deduplication runs on CPU. CI installs the CPU-only PyTorch build for the jobs that need the extra and skips the extra elsewhere. GPU builds (CUDA or ROCm) are optional and only used to fine-tune the model on labeled pairs.
4. **One multilingual model for every market.** Comparisons are restricted to the same **Market** and currency and to a recent time window, so international expansion (ADR 0010) adds markets, not models.
5. **The model is chosen by measurement** (#65): about 200 labeled real pairs, including capacity and model traps, compare `paraphrase-multilingual-MiniLM-L12-v2`, `multilingual-e5-small` and `bge-m3` by F1 on the same held-out pairs, with and without the rule guard. The report also records precision, recall, threshold, model size and CPU time per title. The model with the highest F1 wins and is recorded in configuration and in the docs site. Real pairs stay in the private repository (ADR 0001); the public repository ships the labeling tool, the benchmark and a synthetic sample, as ADR 0008 does for niche classification.

**User rationale:** The owner first picked `sentence-transformers` believing PyTorch would be needed anyway for his AI models. Told that no other planned component requires it, he kept the library and chose to install it as an optional extra. Inferred reason over the other options: it keeps fine-tuning on his own offer pairs available, which `fastembed` lacks, and puts the best-known embeddings library in the portfolio, while his rule from ADR 0014 (no external library without need) still holds for the core, the base install and most CI jobs. Installing it always would carry PyTorch into every install and CI run; `fastembed`, alone or as a first step, would give up fine-tuning or force a library swap in the middle of `v0.2.0`. For the model, he chose measurement over picking one up front. Inferred reason: his own data decides instead of a public leaderboard, and the benchmark becomes one more documented comparison in the portfolio, next to ADR 0008's.

## Considered Options

- **Embeddings through a paid API (OpenAI, Gemini, Voyage) stored in SQLite:** High quality and a tiny install, but a cost per offer, a network and quota dependency, and every title sent to a third party.
- **PostgreSQL with `pgvector`:** Common in job descriptions, but a database service running on the owner's PC only for this, and two databases to keep.
- **Dedicated vector database (Qdrant, Chroma):** Another service for what one file covers at this scale.
- **No embeddings yet (rules and TF-IDF only):** Nothing new to install, but it misses rewrites such as "tera" vs. "TB" and drops the AI topic from `v0.2.0`.
- **`sentence-transformers` always installed:** One install path, but PyTorch in every install and every CI job.
- **`fastembed`:** The same models with an ONNX runtime and a much smaller install, but no fine-tuning.
- **`fastembed` first, `sentence-transformers` only if the benchmark shows fine-tuning is needed:** PyTorch only if the numbers ask for it, at the cost of a possible library swap in the middle of `v0.2.0`.
- **Picking `paraphrase-multilingual-MiniLM-L12-v2`, `multilingual-e5-small` or `bge-m3` without measuring:** Faster, but the choice would rest on public benchmarks unrelated to offer titles.

## Consequences

- The package has two install profiles, and tests cover both: the extra's tests are skipped cleanly when it is not installed.
- Labeling about 200 pairs is manual work for the owner before #58 can use a model.
- Dependabot also opens update pull requests for the extra's dependencies; whether they are grouped is left to the CI issue (#9).
- Replacing the library or the vector store later only touches adapters behind `VectorIndex` and the embedding port.
