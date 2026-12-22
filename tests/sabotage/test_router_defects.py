"""Plant Phase 2 defects in isolated copies using the domain sabotage harness (#61)."""

import os
from pathlib import Path

import pytest
import test_domain_sabotage as harness

pytestmark = [
    pytest.mark.sabotage,
    pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="mutmut plants its own defects"),
]
ROUTER = "src/uirasu/app/model_router.py"
GUARDS = ("tests/test_router_cache.py",)
STORE = "tests/contract/test_router_store.py"
DEFECTS = [
    harness.Defect(
        "hop after quota",
        ROUTER,
        "first = await self._call(self.cheap, self.config.model, offer)",
        "try:\n"
        "            first = await self._call(self.cheap, self.config.model, offer)\n"
        "        except ProviderLimitError:\n"
        "            return await self.strong.enrich(offer)",
        GUARDS,
    ),
    harness.Defect(
        "refund errors",
        ROUTER,
        "result = await provider.enrich(offer)",
        "try:\n"
        "            result = await provider.enrich(offer)\n"
        "        except BaseException:\n"
        "            self.ledger.adjust(day, -reserve, self.cap)\n"
        "            raise",
        ("tests/property/test_budget_guard.py",),
    ),
    harness.Defect(
        "lose balance",
        "src/uirasu/adapters/sqlite_enrichment.py",
        "Decimal(row[0])",
        "Decimal(0)",
        (STORE,),
    ),
    harness.Defect(
        "strict threshold",
        ROUTER,
        "confidence >= routing.local_threshold",
        "confidence > routing.local_threshold",
        GUARDS,
    ),
    harness.Defect(
        "stale price",
        ROUTER,
        "                    summary,",
        "                    cached.summary,",
        GUARDS,
    ),
]


def test_control(tmp_path: Path) -> None:
    harness._copy_tree(tmp_path)
    result = harness._run_guards(tmp_path, (*GUARDS, STORE, "tests/property/test_budget_guard.py"))
    assert result.returncode == 0, harness._tail(result)


@pytest.mark.parametrize("defect", DEFECTS, ids=[d.name for d in DEFECTS])
def test_caught(defect: harness.Defect, tmp_path: Path) -> None:
    harness.test_defect_is_caught(defect, tmp_path)
