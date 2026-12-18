# 0089. Evaluate primary-product evidence offline

- **Date:** 2026-12-18
- **Status:** Accepted
- **Decides:** #213, following ADR 0085

## Context and decision

The owner chose a pure domain scorer for reuse and mutation coverage, with the
comparison isolated in a script. Keeping both in scripts would exclude the
scorer from domain mutation checks. Examples use JSONL in data/synthetic so each
case can be reviewed independently and can later include lists. CSV is convenient
in spreadsheets but awkward for nested fields. TOML supports comments at the
cost of more lines per case.

The experiment reuses the configured niche rules on the portion of a title
before a compatibility or bundle marker. A keyword earns two points and a brand
earns one, taking the strongest match per niche. Only a unique two-point winner
overrides the baseline. Ties, brands alone and missing keywords retain the full
title classifier's decision. Only these ambiguous examples qualify for future
similarity evaluation. The running engine still uses its original rules.

## Offline observations

Run `python scripts/evaluate_primary.py` after installing the project locally.
Each synthetic case identifies the expected niche, both predictions, the reason
and any change to routing correctness. Routing compares the example router's
destinations against those for the expected label for a regular BR promotion
from the example source. The report includes per-category precision and recall,
using null for zero denominators.

Of 37 hand-labelled examples, the approaches disagreed on 14. Scoring corrected
12 labels and broke two. It repaired four routes and introduced one wrong route.
A free SSD mentioned first in a smartphone listing attracted a hardware alert.
Nine titles fell back to the baseline, including a case for an SSD that still
routed as hardware. Future similarity work limited to those nine would miss
both confident regressions.

One local pass measured median classification times of 43 microseconds for
the baseline and 103 for scoring including fallback. Timing excludes routing
and file reads. External calls and fees were zero. Local CPU time was not priced.
These targeted examples do not estimate live traffic quality. Keep the scorer
offline pending broader review and a separate evaluation of similarity quality,
latency and cost.
