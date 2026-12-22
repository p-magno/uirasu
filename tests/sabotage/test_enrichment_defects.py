"""Plant Phase 2 defects in isolated copies using the domain sabotage harness (#44)."""

import os
from pathlib import Path

import pytest
import test_domain_sabotage as harness

pytestmark = [
    pytest.mark.sabotage,
    pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="mutmut plants its own defects"),
]
PHASE = "tests/integration/test_two_phase_enrichment.py"
HTTP = "tests/integration/test_enrichment_http.py"
GUARD = "tests/unit/test_enrichment.py"
ROBOTS = "tests/integration/test_enrichment_robots.py"
DEFECTS = [
    harness.Defect(
        "submit waits for the model",
        "src/uirasu/enrichment/dispatcher.py",
        "self._queue.put_nowait(job)",
        "asyncio.get_running_loop().run_until_complete(self._enricher.enrich(offer))",
        (PHASE,),
    ),
    harness.Defect(
        "invented numeric token",
        "src/uirasu/enrichment/guard.py",
        "if number not in titled and",
        "if False and number not in titled and",
        (GUARD,),
    ),
    harness.Defect(
        "keep sending after 429",
        "src/uirasu/enrichment/dispatcher.py",
        "loop.time() < self._until",
        "False",
        (PHASE,),
    ),
    harness.Defect(
        "leak Source",
        "src/uirasu/enrichment/openai_compatible.py",
        '"title": offer.title,',
        '"title": offer.title, "source": offer.source,',
        (HTTP,),
    ),
    harness.Defect(
        "revive an ended post during its first publication",
        "src/uirasu/enrichment/dispatcher.py",
        " or key in self._ended",
        "",
        (PHASE,),
    ),
    harness.Defect(
        "enrich again after a later publication",
        "src/uirasu/app/engine.py",
        " and not _has_public_receipt(before)",
        "",
        (PHASE,),
    ),
    harness.Defect(
        "let the waiting call out after 429",
        "src/uirasu/enrichment/dispatcher.py",
        "sum(call.cancel() for call in self._calls)",
        "len(self._calls)",
        (PHASE, HTTP),
    ),
    harness.Defect(
        "redirects inherit the robots.txt exemption",
        "src/uirasu/gateway/client.py",
        "robots and (chain or self._api is None or not",
        "robots and (self._api is None or not",
        (ROBOTS,),
    ),
    harness.Defect(
        "robots.txt exemption by text prefix",
        "src/uirasu/gateway/ssrf.py",
        'startswith(self.path + "/")',
        "startswith(self.path)",
        (ROBOTS,),
    ),
]


def test_control(tmp_path: Path) -> None:
    harness._copy_tree(tmp_path)
    result = harness._run_guards(tmp_path, (PHASE, HTTP, GUARD, ROBOTS))
    assert result.returncode == 0, harness._tail(result)


@pytest.mark.parametrize("defect", DEFECTS, ids=[d.name for d in DEFECTS])
def test_caught(defect: harness.Defect, tmp_path: Path) -> None:
    harness.test_defect_is_caught(defect, tmp_path)
