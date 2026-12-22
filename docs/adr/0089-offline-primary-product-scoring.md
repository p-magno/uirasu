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
before a compatibility or bundle marker, after dropping a leading bonus of up to
three words ("Mouse incluso com notebook" is scored from "notebook"). A keyword earns two points and a brand
earns one, taking the strongest match per niche. Only a unique two-point winner
overrides the baseline. Ties, brands alone and missing keywords retain the full
title classifier's decision. Only these ambiguous examples qualify for future
similarity evaluation. The running engine still uses its original rules.

## Owner's labelling criterion (2026-12-21)

The owner reviewed the labels and decided three of them, in his words:

- "Tablet e notebook sendo um combo, acredito que seja válido mandar para os dois canais."
- "Mouse incluso com notebook": the notebook is the main product and the mouse
  is a bonus. "Quem está comprando um mouse levaria um notebook também? Ou quem
  está comprando um notebook levaria um mouse também?" The main item is the one
  the shopper goes out to buy; what is taken along is the bonus.
- "Estojo para SSD entra como hardware."

An expected label is therefore one niche or a list of them. A niche in the list
counts towards that niche's precision and recall. A prediction is fully right
only when it names exactly the expected niches; one niche of a combo is reported
as partial. Routing expects the union of the destinations of every expected niche.

## Offline observations

Run `python scripts/evaluate_primary.py` after installing the project locally.
Each synthetic case identifies the expected niches, both predictions, the reason
and any change to routing correctness. Routing compares the example router's
destinations against those for the expected labels for a regular BR promotion
from the example source. The report includes per-category precision and recall,
using null for zero denominators.

Of 37 hand-labelled examples, the current rules are fully right on 24 and the
scorer on 36. They disagree on 12. Scoring corrects 12 labels, breaks none,
repairs four routes and breaks no route. The one miss of both is the combo: a
single niche covers only the notebook half of "Tablet e notebook", although both
niches score two points. Nine titles fall back to the baseline.

Before this review the same examples gave 34 right for the scorer, with two
labels broken and one route broken. Part of the gain is the relabelling of
"Estojo para SSD", and the rest is the leading-bonus rule, written after seeing
these examples. The set is not held out, so 36 of 37 is not an estimate of
quality on new titles. A bonus without "com" or "na compra de" ("SSD brinde
smartphone") is still read as the main product.

One local pass measured median classification times of 49 microseconds for
the baseline and 107 for scoring including fallback. Timing excludes routing
and file reads. External calls and fees were zero. Local CPU time was not priced.
These targeted examples do not estimate live traffic quality. Keep the scorer
offline pending broader review and a separate evaluation of similarity quality,
latency and cost.
