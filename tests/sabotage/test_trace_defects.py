"""Trace boundary defects (ADR 0023)."""

import os
from pathlib import Path

import pytest
import test_domain_sabotage as harness

pytestmark = [
    pytest.mark.sabotage,
    pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="mutmut plants its own defects"),
]
PORT = "src/uirasu/app/telemetry.py"
HTTP = "src/uirasu/enrichment/openai_compatible.py"
GUARDS = ("tests/test_telemetry.py",)
DEFECTS = [
    harness.Defect(
        "export raw", PORT, "parent=parent, **clean", "parent=parent, **attributes", GUARDS
    ),
    harness.Defect(
        "free unknown",
        HTTP,
        "if price is not None:",
        "if price is None:\n            span.set(cost_usd=0)\n        else:",
        GUARDS,
    ),
    harness.Defect("hide failure", PORT, "raise  # application error", "return", GUARDS),
    harness.Defect(
        "bill quota",
        HTTP,
        "raise ProviderLimitError(wait)",
        "span.set(cost_usd=1)\n            raise ProviderLimitError(wait)",
        GUARDS,
    ),
]


def test_control(tmp_path: Path) -> None:
    harness._copy_tree(tmp_path)
    result = harness._run_guards(tmp_path, GUARDS)
    assert result.returncode == 0, harness._tail(result)


@pytest.mark.parametrize("defect", DEFECTS, ids=[d.name for d in DEFECTS])
def test_caught(defect: harness.Defect, tmp_path: Path) -> None:
    harness.test_defect_is_caught(defect, tmp_path)
