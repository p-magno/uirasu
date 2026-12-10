# 0019. `scikit-learn` and `skops` Serialization as an Optional Extra for Supervised ML

- **Date:** 2026-12-10
- **Status:** Accepted
- **Decides:** #5

## Context

`v0.3.0` adds Stage 2 of the three-stage AI/ML track defined in ADR 0008: a locally trained supervised classifier behind the `NicheClassifier` port, also reused for comment-signal classification (for example out-of-stock reports vs. sarcasm), targeting offline inference under 5 ms per **Offer** with zero API cost. Training scripts, evaluation code, and a small synthetic labeled dataset live in the public repository; real collected offers and privately trained weights stay in the private repository (ADR 0001, ADR 0008).

Standard Python ML persistence (`pickle` and `joblib`) executes arbitrary code on load, so deserializing an untrusted or tampered model file poses a code-execution risk. Two choices had to be made: which supervised ML library to adopt, and which safe serialization format to persist trained models in.

## Decision

1. **`scikit-learn` (TF-IDF + `LinearSVC` / `LogisticRegression`)** implements the Stage 2 supervised `NicheClassifier` and comment-signal classifier (#43), isolated behind the `NicheClassifier` port so the domain core remains free of third-party libraries (ADR 0013).
2. **Optional extra `uirasu[ml]`.** `scikit-learn` and `skops` are installed only through the `[ml]` optional extra, matching the extra boundary used by ADR 0016 for `uirasu[embeddings]`. The base package and domain core never import them; when the extra is not installed, Stage 1 TOML **Niche** rules remain available without error.
3. **Safe model serialization with `skops.io`.** Trained pipelines are persisted and loaded exclusively with `skops.io`, checking `get_untrusted_types` against an explicit allow-list of trusted types before loading. Neither `pickle` nor `joblib` is used to load model artifacts. Real datasets and trained weights stay in the private repository (ADR 0001).
4. **Reproducible comparison** (#45): the trained model is evaluated on the same held-out split alongside Stage 1 rules and Stage 3 async LLM enrichment, reporting F1-score, confusion matrix, p95 latency, and cost.

**User rationale:** The owner chose `scikit-learn` (TF-IDF + `LinearSVC`/`LogisticRegression`) with `skops` serialization in an optional `[ml]` extra. Reasons over the other options: linear TF-IDF classifiers deliver sub-millisecond local inference with small, inspectable feature weights and build industry-standard `scikit-learn` workflow skills (n-gram feature engineering, cross-validation, confusion matrices), while `skops.io` removes `pickle` arbitrary-code-execution risk without adding a separate inference runtime; placing both in `[ml]` keeps the core and base install lightweight (ADRs 0013, 0014, 0016). Exporting to ONNX (`skl2onnx` + `onnxruntime`) brings a heavier runtime dependency and export friction for text pipelines without a cross-language requirement; `LightGBM` is slower to train and harder to inspect on small offer datasets than linear TF-IDF; a pure-Python Naive Bayes classifier avoids external packages at the cost of weaker accuracy and gives up `scikit-learn` evaluation tooling in the portfolio.

## Considered Options

- **`scikit-learn` + `ONNX` (`skl2onnx` + `onnxruntime`):** Safe, language-agnostic inference format, but pulls the heavier `onnxruntime` dependency and adds export friction for text feature pipelines.
- **`LightGBM` + TF-IDF:** Naturally combines text and structured numeric features (such as discount percentage and store) in one model, but trains and infers more slowly and is harder to inspect than linear TF-IDF on small datasets.
- **Pure-Python Naive Bayes / linear classifier (zero ML dependencies):** Zero external dependencies and fully transparent probability math, but lower accuracy, less evaluation tooling, and no `scikit-learn` pipeline experience in the portfolio.

## Consequences

- The package has an optional `[ml]` install profile tested alongside the base install; `[ml]` tests skip cleanly when the extra is absent.
- Model loading enforces an explicit `skops` trusted-type allow-list and refuses `pickle`/`joblib` artifacts.
- Nuanced sarcasm or phrasing beyond linear TF-IDF is left to optional Stage 3 async LLM enrichment (ADR 0008, ADR 0020).
- Replacing the classifier library or model family later only touches adapters behind `NicheClassifier`.
