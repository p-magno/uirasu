# Offline Stage 2 classification

The optional `uirasu[ml]` extra trains a **Niche** classifier from **Offer** titles and
a separate comment classifier for stock reports, sarcasm and other messages (ADR 0019).
Both run locally with no API calls. The engine still uses the Stage 1 rules.

## Reproduce the experiment

From a checkout, run `uv sync --locked --extra ml` and activate the virtual environment.
For an installed package, use `pip install "uirasu[ml]"` and supply your own data paths.

```sh
python -m uirasu.ml train --task niche --data data/synthetic/niche_offers.jsonl --out niche.skops
python -m uirasu.ml evaluate --task niche --data data/synthetic/niche_offers.jsonl --model niche.skops --json
python -m uirasu.ml train --task comments --data data/synthetic/comment_signals.jsonl --out comments.skops
python -m uirasu.ml evaluate --task comments --data data/synthetic/comment_signals.jsonl --model comments.skops --json
uv run pytest -s tests/integration/test_ml_pipeline.py
```

The integration test also runs the sample TOML rules on exactly the same held-out titles.
Use `uirasu.ml.metrics.metrics(truth, predicted)` for another classifier. This standard-library
function uses the sorted union of labels, counts undefined precision or recall as zero and
averages class F1 scores with equal weight.

## Train on private examples

Keep private data and trained files outside this public repository (ADR 0001).
Write one UTF-8 JSON object per line, with these fields for each task.

```json
{"id":"t01","title":"monitor de mesa violeta","niche":"monitors_tvs","group":"violet-display","split":"train"}
{"id":"c01","text":"acabou na retirada","signal":"out_of_stock","group":"pickup-empty","split":"train"}
```

Use separate files and substitute their paths in the commands. Pass a regular file
in the selected directory. Absolute paths and relative paths such as
`../private/offers.jsonl` work. A file link pointing outside its directory is rejected. Give each record a unique
string ID and each product or base phrase a group. Assign entire groups to either
`train` or `test` before training. Check for duplicate texts after removing accents, case,
spacing and punctuation. Include at least two training classes and reserve unseen families
from each class for evaluation. Use your own lowercase Niche IDs or `uncategorized`.
Comment labels are `other`, `out_of_stock` and `sarcasm`.

The fitted pipeline combines word unigrams and bigrams with character sequences of length
3–5 inside word boundaries. Both TF-IDF vocabularies and logistic regression (SAGA, seed 43)
see training records only. Use the same locked environment when repeating an experiment.

```python
from pathlib import Path
from uirasu.ml.model import TrainedNicheClassifier, TrainedCommentSignalClassifier

offers = TrainedNicheClassifier(Path("niche.skops"), min_confidence=0.4)
prediction = offers.predict("monitor de mesa violeta")
assignment = offers.classify("monitor de mesa violeta")
comments = TrainedCommentSignalClassifier(Path("comments.skops"))
signal = comments.classify("acabou na retirada")
```

`predict` returns a frozen label and confidence before thresholding (ADR 0021).
Confidence is the largest estimated class probability. It has no calibration guarantee.
`classify` applies the minimum (default 0) and returns a single `NicheAssignment` or a
signal string. Below the minimum, or with no recognized features, the respective fallbacks
are `uncategorized` and `other`. With no features the confidence is zero. A title can
only yield one Niche here, even for a bundle.

## Results on synthetic Brazilian Portuguese

Local run on macOS arm64, Python 3.13.16, scikit-learn 1.10.0. Latencies measure one
call at a time after ten warm-up calls, using nearest ranks and excluding model loading.

| Task | Train | Test | Macro F1 | p50 (ms) | p95 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Niche, Stage 1 rules | — | 280 | 0.8199 | — | — |
| Niche, Stage 2 | 840 | 280 | 0.6837 | 0.770 | 1.583 |
| Comments, Stage 2 | 135 | 45 | 0.6022 | 0.709 | 1.783 |

The rules won this comparison. The synthetic vocabulary overlaps with the example rules.
Each class has just five independent test families with two title variants or three
comment variants each. These scores cannot establish performance on real posts.
For instance, 9 of 15 neutral or unrelated comments were mistaken for stock reports.
Short replies often need conversational context. Do not treat a prediction as proof of stock.

### Stage 2 confusion matrices

Rows are true classes. Columns are predictions. The tables show the full matrices in
sparse form, omitting zero cells. The JSON output also includes the dense matrix and
the ordered label list.

#### Niches

| Actual | Precision | Recall | F1 | Predicted counts |
| --- | ---: | ---: | ---: | --- |
| `appliances` | 0.857 | 0.600 | 0.706 | `appliances` 6, `beauty` 2, `furniture` 1, `sports` 1 |
| `audio` | 0.667 | 0.800 | 0.727 | `audio` 8, `pets` 1, `uncategorized` 1 |
| `automotive` | 0.769 | 1.000 | 0.870 | `automotive` 10 |
| `beauty` | 0.667 | 0.800 | 0.727 | `beauty` 8, `supplements` 2 |
| `books` | 0.857 | 0.600 | 0.706 | `books` 6, `fashion` 1, `kitchen_home` 1, `toys_baby` 2 |
| `collectibles` | 1.000 | 0.400 | 0.571 | `audio` 2, `books` 1, `collectibles` 4, `sports` 1, `store_campaigns` 1, `toys_baby` 1 |
| `fashion` | 0.500 | 0.100 | 0.167 | `appliances` 1, `automotive` 1, `fashion` 1, `games` 1, `groceries` 1, `kitchen_home` 1, `sports` 1, `toys_baby` 1, `uncategorized` 2 |
| `furniture` | 0.667 | 0.600 | 0.632 | `furniture` 6, `kitchen_home` 2, `networking` 1, `peripherals` 1 |
| `games` | 0.818 | 0.900 | 0.857 | `games` 9, `tools` 1 |
| `groceries` | 0.600 | 0.600 | 0.600 | `groceries` 6, `phones` 1, `toys_baby` 1, `uncategorized` 2 |
| `hardware` | 1.000 | 0.500 | 0.667 | `hardware` 5, `sports` 4, `toys_baby` 1 |
| `kitchen_home` | 0.438 | 0.700 | 0.538 | `groceries` 1, `kitchen_home` 7, `tools` 2 |
| `monitors_tvs` | 0.600 | 0.300 | 0.400 | `beauty` 1, `furniture` 1, `games` 1, `monitors_tvs` 3, `notebooks` 2, `pets` 1, `toys_baby` 1 |
| `networking` | 0.769 | 1.000 | 0.870 | `networking` 10 |
| `notebooks` | 0.833 | 1.000 | 0.909 | `notebooks` 10 |
| `peripherals` | 0.857 | 0.600 | 0.706 | `audio` 2, `peripherals` 6, `power` 1, `uncategorized` 1 |
| `pets` | 0.769 | 1.000 | 0.870 | `pets` 10 |
| `phones` | 0.857 | 0.600 | 0.706 | `monitors_tvs` 1, `phones` 6, `smart_home` 2, `sports` 1 |
| `power` | 0.909 | 1.000 | 0.952 | `power` 10 |
| `printing_3d` | 1.000 | 1.000 | 1.000 | `printing_3d` 10 |
| `smart_home` | 0.667 | 0.800 | 0.727 | `automotive` 2, `smart_home` 8 |
| `sports` | 0.400 | 0.600 | 0.480 | `kitchen_home` 1, `networking` 2, `pets` 1, `sports` 6 |
| `store_campaigns` | 0.889 | 0.800 | 0.842 | `kitchen_home` 1, `store_campaigns` 8, `tools` 1 |
| `supplements` | 0.700 | 0.700 | 0.700 | `groceries` 2, `sports` 1, `supplements` 7 |
| `tablets` | 0.714 | 1.000 | 0.833 | `tablets` 10 |
| `tools` | 0.500 | 0.400 | 0.444 | `kitchen_home` 2, `monitors_tvs` 1, `smart_home` 2, `supplements` 1, `tools` 4 |
| `toys_baby` | 0.556 | 1.000 | 0.714 | `toys_baby` 10 |
| `uncategorized` | 0.250 | 0.200 | 0.222 | `beauty` 1, `furniture` 1, `kitchen_home` 1, `tablets` 4, `toys_baby` 1, `uncategorized` 2 |

#### Comments

| Actual | Precision | Recall | F1 | Predicted counts |
| --- | ---: | ---: | ---: | --- |
| `other` | 0.571 | 0.267 | 0.364 | `other` 4, `out_of_stock` 9, `sarcasm` 2 |
| `out_of_stock` | 0.500 | 0.800 | 0.615 | `other` 3, `out_of_stock` 12 |
| `sarcasm` | 0.857 | 0.800 | 0.828 | `out_of_stock` 3, `sarcasm` 12 |

## Model files

Pickle and joblib deserialization can execute code. This loader only reads skops archives.
It checks the exact bytes it will load with `get_untrusted_types`. The pipeline needs zero
additional trusted types, so any request for one fails. The archive includes the task,
labels and scikit-learn version. Retrain on version changes. These checks cannot authenticate
the producer or verify training quality. Only use files from a trusted source.
