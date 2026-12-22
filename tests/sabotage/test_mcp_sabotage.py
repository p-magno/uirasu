"""Plant one defect at a time using the project's domain sabotage harness (ADR 0022)."""

from pathlib import Path

import pytest
import test_domain_sabotage as harness

pytestmark = harness.pytestmark
ACCEPTANCE = "tests/test_mcp_assistant.py"
ASSISTANT = "src/uirasu/app/deal_assistant.py"
DEFECTS = (
    harness.Defect(
        "include bug",
        "src/uirasu/adapters/memory_price_history.py",
        "if not o.exclude_from_baseline",
        "if True",
        (ACCEPTANCE + "::test_prompt_injection_in_title_cannot_change_numbers_or_trigger_writes",),
    ),
    harness.Defect(
        "allow writes",
        "src/uirasu/adapters/sqlite_migrations.py",
        "?mode=ro",
        "?mode=rw",
        ("tests/integration/test_mcp_server.py::test_readonly",),
    ),
    harness.Defect(
        "leak source",
        "src/uirasu/app/deal_queries.py",
        "title=_title(product.title)",
        "title=last.source",
        (ACCEPTANCE + "::test_mcp_search_offers_returns_structured_matches",),
    ),
    harness.Defect(
        "ignore budget",
        ASSISTANT,
        "len(steps) >= self.max_steps",
        "False",
        ("tests/unit/test_deal_queries.py::test_step_budget_prevents_extra_read",),
    ),
    harness.Defect(
        "echo planner",
        ASSISTANT,
        "return _answer(steps",
        "return DealAnswer(str(steps[-1][0])) if steps else _answer(steps",
        (ACCEPTANCE + "::test_prompt_injection_in_title_cannot_change_numbers_or_trigger_writes",),
    ),
)


@pytest.mark.parametrize("defect", DEFECTS, ids=lambda d: d.name)
def test_read_guards(defect: harness.Defect, tmp_path: Path) -> None:
    if defect.name == "leak source":
        pytest.importorskip("mcp")
    harness.test_defect_is_caught(defect, tmp_path)
