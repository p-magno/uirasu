"""Sabotage of the skipped Offer Outbox write (issue #252, ADR 0108).

Each case plants one hand-written defect ("from" -> "to") in a copy of ``src`` and runs the Offer
Outbox failure tests against it; the suite passes only when every defect makes them fail.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GUARDS = (
    "tests/unit/test_offer_outbox_alerts.py",
    "tests/integration/test_offer_outbox_failure.py",
)

pytestmark = [
    pytest.mark.sabotage,
    pytest.mark.skipif(
        "MUTANT_UNDER_TEST" in os.environ,
        reason="mutmut runs plant their own defects; the sabotage copies would multiply its cost",
    ),
]

PUBLISHER = "adapters/offer_outbox_publisher.py"
PORT = "ports/publisher.py"
CATCH = "except (OfferOutboxDamagedError, OSError) as error:"
IN_EDIT = '            reason = await self._skipped(file, target, name, "edit", error)'

DEFECTS = {
    "no catch": (PUBLISHER, CATCH, "except () as error:"),
    "catch in publish only": (PUBLISHER, IN_EDIT, "            raise error"),
    "disk errors not caught": (PUBLISHER, CATCH, CATCH.replace(", OSError", "")),
    "damage not caught": (PUBLISHER, CATCH, CATCH.replace("OfferOutboxDamagedError, ", "")),
    "the skip is no rejection": (
        PORT,
        "class DeliverySkippedError(MessageRejectedError):",
        "class DeliverySkippedError(Exception):",
    ),
    "publication recorded on failure": (
        PUBLISHER,
        "            raise DeliverySkippedError(destination.id, reason) from error",
        "            return publication_id",
    ),
    "a cleared file stops the channels": (
        PUBLISHER,
        "raise _PublicationGoneError(publication_id, name, reason)",
        "raise PublicationNotFoundError(publication_id)",
    ),
    "a cleared file breaks the port contract": (
        PUBLISHER,
        "raise _PublicationGoneError(publication_id, name, reason)",
        "raise DeliverySkippedError(name, reason)",
    ),
    "alert on every failure": (PUBLISHER, "now - before < ALERT_COOLDOWN", "False"),
    "one alert ever": (PUBLISHER, "now - before < ALERT_COOLDOWN", "True"),
    "one hour for all files": (
        PUBLISHER,
        "self._alerted_at.get(file)",
        "next(iter(self._alerted_at.values()), None)",
    ),
    "count restarted when nobody was told": (PUBLISHER, "if not delivered:", "if False:"),
    "count never restarted": (PUBLISHER, "if not delivered:", "if True:"),
    "count taken only after the send": (
        PUBLISHER,
        "self._untold[file] = 0  # this",
        "pass  # this",
    ),
    "one clock per spelling of the path": (PUBLISHER, "self.path_of(target).resolve()", "target"),
    "an unresolvable path crashes": (
        PUBLISHER,
        "except (OSError, RuntimeError):",
        "except ZeroDivisionError:",
    ),
    "path leaked": (PUBLISHER, "return PureWindowsPath(target).name", "return target"),
    "error text leaked": (PUBLISHER, 'f"erro de disco ({kind})"', 'f"erro de disco ({error})"'),
    "a raising alert port breaks delivery": (
        PUBLISHER,
        "    except Exception as error:\n        failure",
        "    except ZeroDivisionError as error:\n        failure",
    ),
    "a hanging alert port holds delivery": (PUBLISHER, ", _ALERT_TIMEOUT_SECONDS)", ", 700)"),
    "no log": (PUBLISHER, '"offer outbox write skipped"', '""'),
    "unreadable line crashes": (
        PUBLISHER,
        "except ValueError as error:  # invalid",
        "except ZeroDivisionError as error:  # invalid",
    ),
}


def _run(tree: Path) -> int:
    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("COV_", "COVERAGE")) and key != "PYTEST_ADDOPTS"
    }
    environment["PYTHONPATH"] = str(tree / "src")
    environment["PYTHONDONTWRITEBYTECODE"] = "1"  # a defect of the same size would reuse a .pyc
    options = ["-q", "-x", "-p", "no:cacheprovider", "-p", "no:cov", "-o", "pythonpath=src"]
    return subprocess.run(  # noqa: S603 - fixed arguments
        [sys.executable, "-m", "pytest", *options, *GUARDS],
        cwd=tree,
        env=environment,
        capture_output=True,
        timeout=600,
        check=False,
    ).returncode


@pytest.fixture(scope="module")
def tree(tmp_path_factory: pytest.TempPathFactory) -> Path:
    copy = tmp_path_factory.mktemp("outbox")
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    for name in ("src", "tests", "config"):
        shutil.copytree(ROOT / name, copy / name, ignore=ignore)
    shutil.copy(ROOT / "pyproject.toml", copy / "pyproject.toml")
    assert _run(copy) == 0, "the guard tests must pass without a defect"
    return copy


@pytest.mark.parametrize("name", list(DEFECTS))
def test_the_defect_is_caught(tree: Path, name: str) -> None:
    module, before, after = DEFECTS[name]
    path = tree / "src" / "uirasu" / module
    original = path.read_text(encoding="utf-8")
    assert original.count(before) == 1, f"{before!r} must occur exactly once in {module}"
    path.write_text(original.replace(before, after), encoding="utf-8")
    try:
        assert _run(tree) == 1
    finally:
        path.write_text(original, encoding="utf-8")
