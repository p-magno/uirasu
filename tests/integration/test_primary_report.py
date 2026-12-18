import runpy
from pathlib import Path

import pytest


@pytest.mark.integration
def test_comparison_separates_regressions_from_fixes():
    evaluate = runpy.run_path(
        str(Path(__file__).resolve().parents[2] / "scripts/evaluate_primary.py")
    )["evaluate"]
    report = evaluate(
        [
            {"id": 1, "title": "SSD para notebook", "expected": "hardware"},
            {"id": 2, "title": "SSD de brinde com smartphone", "expected": "phones"},
            {"id": 3, "title": "Capa para tablet", "expected": "uncategorized"},
        ]
    )
    assert report["disagreements"] == 2
    assert report["corrections"] == report["routing_fixes"] == 1
    assert report["regressions"] == report["routing_regressions"] == 1
    assert report["similarity_candidates"] == [3]
    assert report["by_category"]["hardware"]["candidate"] == dict(
        precision=0.5, recall=1, false_matches=1, missed=0
    )
    assert report["by_category"]["hardware"]["baseline"]["precision"] is None
