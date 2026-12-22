"""Compare primary-product predictions and routing offline, without publishing."""

import json
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from uirasu.config import load_config
from uirasu.domain.money import MARKET_BR
from uirasu.domain.niche import UNCATEGORIZED
from uirasu.domain.primary_product import assess
from uirasu.domain.routing import AlertKind

ROOT = Path(__file__).resolve().parents[1]


def wanted(row):
    """The expected niches: one id, or a list for a combo of two main products."""
    expected = row["expected"]
    return {expected} if isinstance(expected, str) else set(expected)


def right(row, field):
    return {row[field]} == wanted(row)


def metrics(rows, field, niche):
    actual = sum(niche in wanted(r) for r in rows)
    predicted = sum(r[field] == niche for r in rows)
    correct = sum(r[field] == niche and niche in wanted(r) for r in rows)
    return {
        "precision": correct / predicted if predicted else None,
        "recall": correct / actual if actual else None,
        "false_matches": predicted - correct,
        "missed": actual - correct,
    }


def evaluate(cases):
    cfg = load_config(ROOT / "config/examples")
    rules = cfg.niche_classifier()
    router = cfg.router()
    routes = {
        key: [
            d.id
            for d in router.route(
                market=MARKET_BR, niche=key, kind=AlertKind.PROMOTION, source="example"
            )
        ]
        for key in [UNCATEGORIZED, *(n.id for n in rules.niches)]
    }
    rows = []
    times = {"baseline": [], "candidate": []}
    for case in cases:
        title = case["title"]
        start = perf_counter_ns()
        baseline = rules.classify(title)
        middle = perf_counter_ns()
        result = assess(title, rules)
        times["candidate"].append(perf_counter_ns() - middle)
        times["baseline"].append(middle - start)
        before, after = baseline.niche, result.assignment.niche
        target = {d for niche in wanted(case) for d in routes[niche]}
        ok_before, ok_after = set(routes[before]) == target, set(routes[after]) == target
        rows.append(
            {
                **case,
                "baseline": before,
                "candidate": after,
                "reason": result.assignment.reason,
                "ambiguous": result.ambiguous,
                "routing_regression": ok_before and not ok_after,
                "routing_fix": ok_after and not ok_before,
            }
        )
    labels = sorted(set().union(*(wanted(r) | {r["baseline"], r["candidate"]} for r in rows)))
    return {
        "cases": rows,
        "similarity_candidates": [r["id"] for r in rows if r["ambiguous"]],
        "disagreements": sum(r["baseline"] != r["candidate"] for r in rows),
        "corrections": sum(right(r, "candidate") and not right(r, "baseline") for r in rows),
        "regressions": sum(right(r, "baseline") and not right(r, "candidate") for r in rows),
        # A combo where the single prediction is only one of the two niches.
        "partial": {
            f: [r["id"] for r in rows if len(wanted(r)) > 1 and r[f] in wanted(r)] for f in times
        },
        "routing_fixes": sum(r["routing_fix"] for r in rows),
        "routing_regressions": sum(r["routing_regression"] for r in rows),
        "by_category": {key: {f: metrics(rows, f, key) for f in times} for key in labels},
        "median_us": {f: median(values) / 1000 for f, values in times.items()},
        "external_calls": 0,
        "external_cost_usd": 0,
    }


if __name__ == "__main__":
    path = ROOT / "data/synthetic/primary_product.jsonl"
    print(
        json.dumps(
            evaluate(map(json.loads, path.read_text(encoding="utf8").splitlines())), indent=2
        )
    )
