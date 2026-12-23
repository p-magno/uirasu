"""Sabotage of the personal-only mark (ADR 0111, #137).

Each case plants one hand-written defect ("from" -> "to") in a copy of ``src`` and runs its guard
tests against it; the suite passes only when every defect makes them fail.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ENGINE_TESTS = "tests/integration/test_personal_only.py"
CONTRACT = "tests/contract/test_personal_only_contract.py"
ROUTER = "tests/unit/test_routing.py::TestPersonalOnly"
PROPERTY = "tests/property/test_personal_only_properties.py"
GUARDS = (ENGINE_TESTS, CONTRACT, ROUTER, PROPERTY)
ENGINE = "app/engine.py"
SQLITE = "adapters/sqlite_repository.py"

pytestmark = [
    pytest.mark.sabotage,
    pytest.mark.skipif(
        "MUTANT_UNDER_TEST" in os.environ,
        reason="mutmut runs plant their own defects; the sabotage copies would multiply its cost",
    ),
]

DEFECTS = {
    "the Router ignores the mark": (
        "domain/routing.py",
        "return source in self.third_party_sources and not personal_only",
        "return source in self.third_party_sources",
        PROPERTY,
    ),
    "routing forgets to ask with the mark": (
        "domain/routing.py",
        "republish = self.republishes(source, personal_only=personal_only)",
        "republish = self.republishes(source)",
        ROUTER,
    ),
    "the Router accepts a personal id for a public channel": (
        "domain/routing.py",
        "if (mixed := mixed_audience(destinations)) is not None:",
        "if (mixed := None) is not None:",
        "tests/unit/test_routing.py::TestOneAddressOneAudience",
    ),
    "the configuration accepts a personal id for a public channel": (
        "config/loader.py",
        "mixed_audience(d.to_destination() for d in routing.destinations)",
        "None",
        "tests/unit/test_config_loader.py",
    ),
    "two spellings of one channel are taken for two": (
        "domain/routing.py",
        'self.target.strip().removeprefix("@").casefold()',
        "self.target",
        "tests/unit/test_routing.py::TestOneAddressOneAudience",
    ),
    "a marked post sent again without a reason erases it": (
        ENGINE,
        "elif stored is not None and offer.personal_only and offer.personal_only_reason is None:",
        "elif False:",
        f"{ENGINE_TESTS}::test_a_marked_post_sent_again_keeps_the_reason_unless_it_brings_another",
    ),
    "a marked-only rule takes every Offer": (
        "domain/routing.py",
        "and (personal_only or not self.marked_only)",
        "",
        f"{ENGINE_TESTS}::test_the_trial_channel_never_gets_a_good_title",
    ),
    "a marked-only rule never applies": (
        "domain/routing.py",
        "and (personal_only or not self.marked_only)",
        "and not self.marked_only",
        f"{ENGINE_TESTS}::test_the_trial_channel_gets_every_marked_offer_with_its_reason",
    ),
    "a restart forgets the reason": (
        SQLITE,
        '"personal_only_reason": offer.personal_only_reason,',
        "",
        f"{ENGINE_TESTS}::test_the_trial_channel_gets_every_marked_offer_with_its_reason",
    ),
    "a post sent again loses its reason": (
        ENGINE,
        "personal_only_reason=stored.offer.personal_only_reason,",
        "",
        f"{ENGINE_TESTS}::test_a_post_sent_again_without_the_mark_keeps_the_reason",
    ),
    "the normalizer drops the mark": (
        "domain/offer.py",
        "personal_only=raw.personal_only,",
        "personal_only=False,",
        CONTRACT,
    ),
    "a restart forgets the mark": (
        SQLITE,
        '"personal_only": offer.personal_only,',
        '"personal_only": False,',
        f"{ENGINE_TESTS}::test_a_marked_offer_reaches_only_the_owner_on_every_path",
    ),
    "the engine routes without the mark": (
        ENGINE,
        "                personal_only=offer.personal_only,\n",
        "",
        f"{ENGINE_TESTS}::test_a_marked_offer_reaches_only_the_owner_on_every_path",
    ),
    "a channel watch rule gets a marked Offer": (
        ENGINE,
        "republish = self._router.republishes(source, personal_only=offer.personal_only)",
        "republish = self._router.republishes(source)",
        f"{ENGINE_TESTS}::test_a_watch_rule_on_a_channel_does_not_get_it",
    ),
    "a Perk is routed without the mark": (
        ENGINE,
        "            personal_only=personal_only,\n",
        "",
        f"{ENGINE_TESTS}::test_a_marked_perk_reaches_only_the_owner_and_leaves_the_channels_open",
    ),
    "a marked Perk uses up the public window": (
        ENGINE,
        "if not personal_only:\n            self._perks_published[key] = now",
        "self._perks_published[key] = now",
        f"{ENGINE_TESTS}::test_a_marked_perk_reaches_only_the_owner_and_leaves_the_channels_open",
    ),
    "an edit follows a Destination that became public": (
        ENGINE,
        "if stored.offer.personal_only and not destination.is_personal:",
        "if False:",
        f"{ENGINE_TESTS}::test_an_edit_does_not_follow_a_destination_that_became_public",
    ),
    "a subscriber gets a marked Offer": (
        "app/subscriber_delivery.py",
        "if offer.personal_only or not self._open():",
        "if not self._open():",
        f"{ENGINE_TESTS}::test_a_subscriber_is_not_the_owner",
    ),
    "a marked Offer goes to the enrichment model": (
        ENGINE,
        "if self.dispatcher is None or offer.personal_only:",
        "if self.dispatcher is None:",
        f"{ENGINE_TESTS}::test_a_marked_offer_never_goes_to_the_enrichment_model",
    ),
    "a doubtful title names the product": (
        ENGINE,
        "title = str(offer.product_key) if known is None else known.title",
        "title = offer.title",
        f"{ENGINE_TESTS}::test_a_doubtful_title_never_names_the_product_in_the_price_history",
    ),
    "in memory, a marked Offer uses up the public window": (
        "domain/offer.py",
        "key = (*offer.dedup_key, offer.personal_only)",
        "key = (*offer.dedup_key, False)",
        CONTRACT,
    ),
    "in SQLite, a marked Offer uses up the public window": (
        SQLITE,
        "(*self._row_key(offer, offer.personal_only), _time",
        "(*self._row_key(offer, False), _time",
        CONTRACT,
    ),
    "the owner gets the same Offer twice": (
        ENGINE,
        "told = self._owner_told(decision.twins)",
        "told = {}",
        f"{ENGINE_TESTS}::test_a_good_title_after_a_marked_one_still_reaches_the_channels",
    ),
    "an edit of the marked post writes the doubtful title back": (
        ENGINE,
        "if keeper is not None:",
        "if False:",
        f"{ENGINE_TESTS}::test_an_edit_of_the_marked_post_leaves_the_taken_over_message_alone",
    ),
    "the owner gets a marked Perk again": (
        ENGINE,
        "self._perks_published[told] = now",
        "pass",
        f"{ENGINE_TESTS}::test_a_marked_perk_reaches_only_the_owner_and_leaves_the_channels_open",
    ),
    "the price of the twin is recorded twice": (
        ENGINE,
        "if not any(self._is_twin(o, decision.twins) for o in recorded):",
        "if True:",
        f"{ENGINE_TESTS}::test_a_good_title_after_a_marked_one_still_reaches_the_channels",
    ),
    "the price of the twin counts as history": (
        ENGINE,
        "others = [o for o in history if not self._is_twin(o, twins)]",
        "others = history",
        f"{ENGINE_TESTS}::test_a_marked_price_does_not_count_in_the_decision_about_its_twin",
    ),
    "a post sent again loses its mark": (
        ENGINE,
        "                personal_only=True,\n",
        "",
        f"{ENGINE_TESTS}::test_a_post_sent_again_never_loses_its_mark",
    ),
}


def _run(tree: Path, *guards: str) -> int:
    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("COV_", "COVERAGE")) and key != "PYTEST_ADDOPTS"
    }
    environment["PYTHONPATH"] = str(tree / "src")
    # Two defects of the same length planted within one second would share stale bytecode.
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    options = ["-q", "-x", "-p", "no:cacheprovider", "-p", "no:cov", "-o", "pythonpath=src"]
    return subprocess.run(  # noqa: S603 - fixed arguments
        [sys.executable, "-m", "pytest", *options, *guards],
        cwd=tree,
        env=environment,
        capture_output=True,
        timeout=600,
        check=False,
    ).returncode


@pytest.fixture(scope="module")
def tree(tmp_path_factory: pytest.TempPathFactory) -> Path:
    copy = tmp_path_factory.mktemp("personal")
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    for name in ("src", "tests", "config"):
        shutil.copytree(ROOT / name, copy / name, ignore=ignore)
    shutil.copy(ROOT / "pyproject.toml", copy / "pyproject.toml")
    assert _run(copy, *GUARDS) == 0, "the guard tests must pass without a defect"
    return copy


@pytest.mark.parametrize("name", list(DEFECTS))
def test_the_defect_is_caught(tree: Path, name: str) -> None:
    module, before, after, guard = DEFECTS[name]
    path = tree / "src" / "uirasu" / module
    original = path.read_text(encoding="utf-8")
    assert original.count(before) == 1, f"{before!r} must occur exactly once in {module}"
    path.write_text(original.replace(before, after), encoding="utf-8")
    try:
        assert _run(tree, guard) == 1  # a failed test, not a crash or a collection error
    finally:
        path.write_text(original, encoding="utf-8")
