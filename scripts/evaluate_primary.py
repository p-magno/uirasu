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


def metrics(rows, field, niche):
    actual = sum(r["expected"] == niche for r in rows)
    predicted = sum(r[field] == niche for r in rows)
    correct = sum(r["expected"] == r[field] == niche for r in rows)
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
        target = routes[case["expected"]]
        rows.append(
            {
                **case,
                "baseline": before,
                "candidate": after,
                "reason": result.assignment.reason,
                "ambiguous": result.ambiguous,
                "routing_regression": routes[before] == target != routes[after],
                "routing_fix": routes[before] != target == routes[after],
            }
        )
    labels = sorted({r[k] for r in rows for k in ("expected", "baseline", "candidate")})
    return {
        "cases": rows,
        "similarity_candidates": [r["id"] for r in rows if r["ambiguous"]],
        "disagreements": sum(r["baseline"] != r["candidate"] for r in rows),
        "corrections": sum(r["baseline"] != r["expected"] == r["candidate"] for r in rows),
        "regressions": sum(r["baseline"] == r["expected"] != r["candidate"] for r in rows),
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
