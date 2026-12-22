# Rules, trained ML and LLM on the same titles

This page compares the three stages of the **Niche** classifier planned in
[ADR 0008](adr/0008-niches-two-phase-publication-and-ai-training-track.md): the TOML rules,
the [trained classifier](ml-classifier.md) and the LLM behind
[Phase 2 enrichment](enrichment.md).

On this data the rules came first, the trained model second and the LLM last, far behind.
The LLM is a small one (3.2 billion parameters) running on a laptop. Its result says nothing
about larger models.

## Reproduce it

From a checkout, after `uv sync --locked --extra ml`:

```sh
uv run python -m uirasu.ml benchmark                 # Markdown tables, recorded LLM answers
uv run python -m uirasu.ml benchmark --json          # the full structured report
uv run python -m uirasu.ml benchmark --llm off       # rules and trained ML only
uv run python -m uirasu.ml benchmark --update-doc docs/ml-benchmark.md
```

These modes make no network calls. A test runs the `recorded` mode and checks that the tables
below match it, apart from the latencies.

## How it was measured

- **Titles:** the 280 `test` titles of `data/synthetic/niche_offers.jsonl`, in 140 families.
  All three stages receive exactly these titles.
- **Niches:** the 27 Niches of `config/examples/niches.toml`, plus `uncategorized`. The command
  stops if the labels and the configuration differ.
- **Trained ML:** trained during the run, on the `train` titles only.
- **LLM request:** built by the same adapter Uirasu uses, one call at a time, with the default
  sampling of the server. The data has titles only, so every request carries the same
  store (`Loja Exemplo`) and price (`R$ 99,90`), even when the title mentions another price.
- **LLM answers:** a `null` Niche means `uncategorized`. A Niche outside the list
  (`unknown_niche`), output that fails validation (`invalid_response`), an HTTP error
  (`refused`) and a `timeout` are failures. They appear as `(invalid)` in the matrix and count as
  wrong for every title. In production all of them leave the Offer without a proposed Niche.
- **Macro averages:** the plain mean over the 28 classes. `(invalid)` is not a class of its own.
- **95% interval:** 1,000 resamples with a fixed seed. Each one redraws whole families
  inside each Niche, because variants of one title are not independent.

## Results

<!-- benchmark:results:start -->

| Stage | Macro F1 | 95% interval | Macro precision | Macro recall | Invalid or refused | Input tokens | Output tokens | USD per 1,000 Offers |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Stage 1, TOML rules | 0.8199 | 0.7617 to 0.8574 | 0.9477 | 0.7786 | 0 | 0.0 | 0.0 | 0.0000 |
| Stage 2, trained ML | 0.6837 | 0.6135 to 0.7350 | 0.7182 | 0.7000 | 0 | 0.0 | 0.0 | 0.0000 |
| Stage 3, LLM | 0.2125 | 0.1644 to 0.2480 | 0.3440 | 0.2286 | 85 (`invalid_response` 1, `unknown_niche` 84) | 367.7 | 25.7 | 0.0000 |

LLM answers: Llama 3.2 3B, `llama3.2:latest`, digest `a80c4f17acd5`, 3.2B parameters, Q4_K_M, 2026-12-22, Apple M5, 16 GB, timeout 15 s.

### F1 by Niche

| Niche | Stage 1, TOML rules | Stage 2, trained ML | Stage 3, LLM |
| --- | --- | --- | --- |
| `appliances` | 1.000 | 0.706 | 0.182 |
| `audio` | 0.889 | 0.727 | 0.625 |
| `automotive` | 0.571 | 0.870 | 0.308 |
| `beauty` | 1.000 | 0.727 | 0.000 |
| `books` | 0.750 | 0.706 | 0.000 |
| `collectibles` | 0.333 | 0.571 | 0.195 |
| `fashion` | 0.783 | 0.167 | 0.429 |
| `furniture` | 0.842 | 0.632 | 0.609 |
| `games` | 0.824 | 0.857 | 0.414 |
| `groceries` | 0.889 | 0.600 | 0.000 |
| `hardware` | 0.889 | 0.667 | 0.000 |
| `kitchen_home` | 1.000 | 0.538 | 0.000 |
| `monitors_tvs` | 0.750 | 0.400 | 0.375 |
| `networking` | 0.750 | 0.870 | 0.429 |
| `notebooks` | 1.000 | 0.909 | 0.571 |
| `peripherals` | 1.000 | 0.706 | 0.182 |
| `pets` | 0.889 | 0.870 | 0.000 |
| `phones` | 0.750 | 0.706 | 0.609 |
| `power` | 1.000 | 0.952 | 0.000 |
| `printing_3d` | 0.824 | 1.000 | 0.500 |
| `smart_home` | 0.750 | 0.727 | 0.000 |
| `sports` | 0.889 | 0.480 | 0.000 |
| `store_campaigns` | 1.000 | 0.842 | 0.000 |
| `supplements` | 1.000 | 0.700 | 0.000 |
| `tablets` | 0.571 | 0.833 | 0.343 |
| `tools` | 0.947 | 0.444 | 0.182 |
| `toys_baby` | 0.800 | 0.714 | 0.000 |
| `uncategorized` | 0.267 | 0.222 | 0.000 |

### Confusion matrix: Stage 1, TOML rules

| Actual | Predicted |
| --- | --- |
| `appliances` | `appliances` 10 |
| `audio` | `audio` 8, `uncategorized` 2 |
| `automotive` | `automotive` 4, `furniture` 1, `uncategorized` 5 |
| `beauty` | `beauty` 10 |
| `books` | `books` 6, `uncategorized` 4 |
| `collectibles` | `collectibles` 2, `uncategorized` 8 |
| `fashion` | `fashion` 9, `uncategorized` 1 |
| `furniture` | `furniture` 8, `uncategorized` 2 |
| `games` | `games` 7, `uncategorized` 3 |
| `groceries` | `groceries` 8, `uncategorized` 2 |
| `hardware` | `hardware` 8, `uncategorized` 2 |
| `kitchen_home` | `kitchen_home` 10 |
| `monitors_tvs` | `monitors_tvs` 6, `uncategorized` 4 |
| `networking` | `networking` 6, `uncategorized` 4 |
| `notebooks` | `notebooks` 10 |
| `peripherals` | `peripherals` 10 |
| `pets` | `pets` 8, `uncategorized` 2 |
| `phones` | `fashion` 2, `phones` 6, `uncategorized` 2 |
| `power` | `power` 10 |
| `printing_3d` | `printing_3d` 7, `uncategorized` 3 |
| `smart_home` | `smart_home` 6, `uncategorized` 4 |
| `sports` | `sports` 8, `uncategorized` 2 |
| `store_campaigns` | `store_campaigns` 10 |
| `supplements` | `supplements` 10 |
| `tablets` | `tablets` 4, `toys_baby` 2, `uncategorized` 4 |
| `tools` | `tools` 9, `uncategorized` 1 |
| `toys_baby` | `fashion` 2, `toys_baby` 8 |
| `uncategorized` | `uncategorized` 10 |

### Confusion matrix: Stage 2, trained ML

| Actual | Predicted |
| --- | --- |
| `appliances` | `appliances` 6, `beauty` 2, `furniture` 1, `sports` 1 |
| `audio` | `audio` 8, `pets` 1, `uncategorized` 1 |
| `automotive` | `automotive` 10 |
| `beauty` | `beauty` 8, `supplements` 2 |
| `books` | `books` 6, `fashion` 1, `kitchen_home` 1, `toys_baby` 2 |
| `collectibles` | `audio` 2, `books` 1, `collectibles` 4, `sports` 1, `store_campaigns` 1, `toys_baby` 1 |
| `fashion` | `appliances` 1, `automotive` 1, `fashion` 1, `games` 1, `groceries` 1, `kitchen_home` 1, `sports` 1, `toys_baby` 1, `uncategorized` 2 |
| `furniture` | `furniture` 6, `kitchen_home` 2, `networking` 1, `peripherals` 1 |
| `games` | `games` 9, `tools` 1 |
| `groceries` | `groceries` 6, `phones` 1, `toys_baby` 1, `uncategorized` 2 |
| `hardware` | `hardware` 5, `sports` 4, `toys_baby` 1 |
| `kitchen_home` | `groceries` 1, `kitchen_home` 7, `tools` 2 |
| `monitors_tvs` | `beauty` 1, `furniture` 1, `games` 1, `monitors_tvs` 3, `notebooks` 2, `pets` 1, `toys_baby` 1 |
| `networking` | `networking` 10 |
| `notebooks` | `notebooks` 10 |
| `peripherals` | `audio` 2, `peripherals` 6, `power` 1, `uncategorized` 1 |
| `pets` | `pets` 10 |
| `phones` | `monitors_tvs` 1, `phones` 6, `smart_home` 2, `sports` 1 |
| `power` | `power` 10 |
| `printing_3d` | `printing_3d` 10 |
| `smart_home` | `automotive` 2, `smart_home` 8 |
| `sports` | `kitchen_home` 1, `networking` 2, `pets` 1, `sports` 6 |
| `store_campaigns` | `kitchen_home` 1, `store_campaigns` 8, `tools` 1 |
| `supplements` | `groceries` 2, `sports` 1, `supplements` 7 |
| `tablets` | `tablets` 10 |
| `tools` | `kitchen_home` 2, `monitors_tvs` 1, `smart_home` 2, `supplements` 1, `tools` 4 |
| `toys_baby` | `toys_baby` 10 |
| `uncategorized` | `beauty` 1, `furniture` 1, `kitchen_home` 1, `tablets` 4, `toys_baby` 1, `uncategorized` 2 |

### Confusion matrix: Stage 3, LLM

| Actual | Predicted |
| --- | --- |
| `appliances` | `(invalid)` 4, `appliances` 1, `collectibles` 2, `fashion` 1, `kitchen_home` 1, `tablets` 1 |
| `audio` | `audio` 5, `phones` 4, `tablets` 1 |
| `automotive` | `(invalid)` 4, `automotive` 2, `collectibles` 2, `printing_3d` 2 |
| `beauty` | `(invalid)` 3, `collectibles` 4, `games` 1, `supplements` 2 |
| `books` | `(invalid)` 4, `collectibles` 4, `games` 2 |
| `collectibles` | `(invalid)` 1, `collectibles` 8, `games` 1 |
| `fashion` | `(invalid)` 1, `collectibles` 3, `fashion` 3, `games` 2, `tablets` 1 |
| `furniture` | `(invalid)` 2, `furniture` 7, `games` 1 |
| `games` | `(invalid)` 2, `collectibles` 2, `games` 6 |
| `groceries` | `(invalid)` 5, `books` 1, `collectibles` 1, `tablets` 2, `uncategorized` 1 |
| `hardware` | `(invalid)` 3, `collectibles` 6, `tablets` 1 |
| `kitchen_home` | `(invalid)` 3, `collectibles` 1, `furniture` 1, `games` 1, `printing_3d` 3, `tablets` 1 |
| `monitors_tvs` | `(invalid)` 5, `collectibles` 1, `monitors_tvs` 3, `tablets` 1 |
| `networking` | `(invalid)` 5, `collectibles` 1, `games` 1, `networking` 3 |
| `notebooks` | `(invalid)` 5, `notebooks` 4, `tablets` 1 |
| `peripherals` | `(invalid)` 2, `audio` 1, `collectibles` 4, `peripherals` 1, `printing_3d` 1, `tablets` 1 |
| `pets` | `(invalid)` 3, `collectibles` 7 |
| `phones` | `(invalid)` 1, `phones` 7, `tablets` 2 |
| `power` | `(invalid)` 4, `automotive` 1, `collectibles` 1, `games` 1, `phones` 1, `printing_3d` 1, `tablets` 1 |
| `printing_3d` | `(invalid)` 2, `collectibles` 1, `printing_3d` 7 |
| `smart_home` | `(invalid)` 2, `collectibles` 4, `furniture` 2, `networking` 1, `printing_3d` 1 |
| `sports` | `(invalid)` 3, `collectibles` 4, `furniture` 1, `games` 1, `printing_3d` 1 |
| `store_campaigns` | `(invalid)` 2, `collectibles` 3, `furniture` 1, `games` 2, `monitors_tvs` 1, `printing_3d` 1 |
| `supplements` | `(invalid)` 4, `collectibles` 5, `tablets` 1 |
| `tablets` | `(invalid)` 3, `phones` 1, `tablets` 6 |
| `tools` | `(invalid)` 4, `collectibles` 3, `furniture` 1, `printing_3d` 1, `tools` 1 |
| `toys_baby` | `(invalid)` 6, `collectibles` 4 |
| `uncategorized` | `(invalid)` 2, `collectibles` 1, `monitors_tvs` 2, `tablets` 5 |

<!-- benchmark:results:end -->

## Latency

<!-- benchmark:latency:start -->

| Stage | p50 (ms) | p95 (ms) | Measured on |
| --- | --- | --- | --- |
| Stage 1, TOML rules | 0.377 | 0.793 | 2026-12-22 |
| Stage 2, trained ML | 1.027 | 1.701 | 2026-12-22 |
| Stage 3, LLM | 1273.622 | 1681.370 | 2026-12-22 |

<!-- benchmark:latency:end -->

Nearest-rank percentiles per title. The rules and the trained model were timed after a warm-up of ten
calls, the LLM after one. LLM times include the HTTP call to the local Ollama server and the
validation of its answer, but not the pause of about one second between requests. They belong to
that laptop, shared with other work at the time, and cannot be compared with a cloud provider.

## Cost

```text
USD per 1,000 Offers = (mean input tokens × input price + mean output tokens × output price) / 1,000
```

Prices are in USD per million tokens. They default to zero, which is right for a local model but
leaves out electricity and hardware. The token means above were measured for this model. Another
model splits text differently, so record it before estimating its cost. To apply prices:

```sh
uv run python -m uirasu.ml benchmark --price-input 0.50 --price-output 2.00
```

Those two numbers only show the syntax. They are not a quote from any provider.

## What the numbers say

- **The rules win.** Their interval does not overlap with the trained model's. They are precise and
  miss some titles, leaving them `uncategorized`.
- **The trained model is second.** It beats the rules in some classes, such as `automotive`,
  `networking` and `tablets`, and is much weaker in others, such as `fashion` and `tools`.
- **This LLM is not usable for choosing a Niche.** It got 64 of 280 titles right. In 84 titles it
  named a Niche that is not in the list, and in 72 it answered `collectibles`, the
  first Niche of the list, although only 10 titles belong there. Its confidence does not help
  either: of the 90 answers with confidence 1.0, 26 were right.

## Limits

- The data is synthetic. It does not prove how any stage performs on real posts.
- The rules were written with words similar to those in the data, which favors the rules.
- Each class has only five test families, so results for a single Niche are weak evidence. The
  interval covers the choice of families, not the difference between synthetic and real titles.
- The LLM answers come from one run of one small model. Sampling is not fixed, so another
  recording will differ. The prompt was not tuned for this comparison.
- The recording checks titles, Niches, store and price. It does not detect a change in the
  instructions sent to the model. After such a change, record again.

## When to use each stage

- **Rules** for routing in **Phase 1**. They are the most accurate here, the fastest and
  explain each decision.
- **Trained ML** when you have enough labeled titles of your own and the rules leave too many Offers
  `uncategorized`. Measure it on your own held-out titles first.
- **LLM** outside Phase 1 only, for summaries or for suggesting labels that a person reviews. Do not let
  a model this small choose the Niche. Record a larger one with this command before trusting it.

## Record another model

Create a directory with an `enrichment.toml` that has `enabled = true` and the model name
([instructions](enrichment.md#enable-ollama-locally)), then run:

```sh
uv run python -m uirasu.ml benchmark --llm live --enrichment /path/to/directory \
  --record answers.jsonl --model-name "Llama 3.2 3B" --digest a80c4f17acd5 \
  --quantization "3.2B parameters, Q4_K_M" --machine "Apple M5, 16 GB"
uv run python -m uirasu.ml benchmark --recorded answers.jsonl
```

The first line of the file states the origin. Each other line has the title id, a hash of the title,
the Niche or the kind of failure, the confidence, the tokens and the latency. A rate limit or an
unreachable provider stops the run, and the unfinished answers stay in a `.partial` file. The run
sends 281 requests, so check the price first when the provider is paid.
