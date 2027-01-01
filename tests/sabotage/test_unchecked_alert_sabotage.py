"""Sabotage of the personal price alert without a checked store link (ADR 0116).

Each case plants one hand-written defect ("from" -> "to") in a copy of ``src`` and runs the guard
tests against it; the suite passes only when every defect makes them fail. The first group opens,
one at a time, each way out an unchecked post must never take.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TEXT_GUARDS = (
    "tests/unit/test_unchecked_offer.py",
    "tests/unit/test_unchecked_alert.py",
    "tests/unit/test_pilot_chat.py",
    "tests/unit/test_feature_flags.py",
)
APP_GUARDS = (
    "tests/integration/test_unchecked_post.py",
    "tests/integration/test_watch_chat_intake.py",
    "tests/unit/test_ops_watcher.py",
)

pytestmark = [
    pytest.mark.sabotage,
    pytest.mark.skipif(
        "MUTANT_UNDER_TEST" in os.environ,
        reason="mutmut runs plant their own defects; the sabotage copies would multiply its cost",
    ),
]

OFFER = "domain/unchecked_offer.py"
FORMATTER = "formatting/formatter.py"
GATE = "app/pilot_chat.py"
FLAGS = "ports/feature_flags.py"
TEXTS = "formatting/texts_pt_br.py"
ENGINE = "app/engine.py"
DELIVERY = "app/subscriber_delivery.py"
INTAKE = "app/watch_chat_intake.py"
RUNNER = "app/runner.py"

HANDLED = "            self._on_unchecked(event)\n"
DISPATCH = "        reason = self.subscribers.dispatch_unchecked(\n"
SENT = "                sent = await publisher.publish(destination, build())\n"
REMEMBER = "                self._remember(match.recipient, match.offer, engine.clock())\n"
ALLOWED = """return self.unchecked_open() and not self._already_told(
                match.recipient, match.offer, engine.clock()
            )"""

APP_DEFECTS = {
    # A way out that must stay closed.
    "a public channel gets it": (
        ENGINE,
        HANDLED,
        HANDLED
        + "            channel = self._router.destinations[1]\n"
        + "            offer = self._normalizer.normalize(event.offer)\n"
        + "            message = self.formatter.alert(\n"
        + '                offer, kind=AlertKind.PROMOTION, link=event.post_url or "https://t.me"\n'
        + "            )\n"
        + "            await self.publishers[channel.publisher].publish(channel, message)\n",
    ),
    "the storefront gets it": (
        ENGINE,
        HANDLED,
        HANDLED
        + '            shop = next(d for d in self._router.destinations if d.id == "storefront")\n'
        + "            offer = self._normalizer.normalize(event.offer)\n"
        + "            message = self.formatter.alert(\n"
        + '                offer, kind=AlertKind.PROMOTION, link="https://example.com/p"\n'
        + "            )\n"
        + "            await self.publishers[shop.publisher].publish(shop, message)\n",
    ),
    "the price history learns it": (
        ENGINE,
        DISPATCH,
        "        found = _price_observation(offer, classify_offer(offer, self._rules))\n"
        "        self.price_history.upsert_product(\n"
        "            offer.product_key, offer.title, offer.market, offer.observed_at\n"
        "        )\n"
        "        self.price_history.record(found)\n" + DISPATCH,
    ),
    "the channels' deduplication learns it": (
        ENGINE,
        DISPATCH,
        "        self._dedup.admit(offer)\n" + DISPATCH,
    ),
    "the model reads it": (
        ENGINE,
        DISPATCH,
        "        self.dispatcher.submit(self, event.source, event.post_id, offer)\n" + DISPATCH,
    ),
    "the post is stored": (
        ENGINE,
        DISPATCH,
        "        self.offers.save(event.source, event.post_id, event.posted_at, offer, None)\n"
        + DISPATCH,
    ),
    "handled as an ordinary post": (
        ENGINE,
        HANDLED,
        HANDLED
        + "            await self._on_post(\n"
        + "                SourcePost(event.source, event.post_id, event.posted_at, event.offer)\n"
        + "            )\n",
    ),
    "it is traced as an offer": (
        ENGINE,
        HANDLED,
        '            with trace("offer", telemetry=self.telemetry):\n    ' + HANDLED,
    ),
    "a receipt is stored": (
        DELIVERY,
        '_log.info("unchecked alert sent"',
        'engine.offers.get(*key[:2])\n            _log.info("unchecked alert sent"',
    ),
    "it hides a silence and forgives the publisher": (
        RUNNER,
        "if not isinstance(event, UncheckedPost):",
        "if event is not None:",
    ),
    "no event counts as activity": (
        RUNNER,
        "if not isinstance(event, UncheckedPost):",
        "if isinstance(event, UncheckedPost):",
    ),
    # Who may be told.
    "a doubtful title": (
        DELIVERY,
        "if offer.personal_only or not self.unchecked_open():",
        "if not self.unchecked_open():",
    ),
    "a perk": (ENGINE, "return  # a Perk is not a priced product", "pass  # a Perk"),
    "a private channel in silence": (DELIVERY, "if post_url is None:", 'if post_url == "":'),
    "the price bug is not passed on": (
        ENGINE,
        "classify_offer(offer, self._rules).is_possible_price_bug,\n            event.post_url",
        "False,\n            event.post_url",
    ),
    # The switch.
    "read while switched off": (
        ENGINE,
        "self.subscribers is None or not self.subscribers.unchecked_open()",
        "self.subscribers is None",
    ),
    "on when not wired": (
        DELIVERY,
        "if self.unchecked is None or not self._open():\n            return False",
        "if self.unchecked is None or not self._open():\n            return self._open()",
    ),
    "the pilot's switch ignored": (
        DELIVERY,
        "self.unchecked is None or not self._open()",
        "self.unchecked is None",
    ),
    "on when unreadable": (
        DELIVERY,
        "return bool(self.unchecked())\n        except Exception:\n            return False",
        "return bool(self.unchecked())\n        except Exception:\n            return True",
    ),
    "not asked again before sending": (
        DELIVERY,
        ALLOWED,
        ALLOWED.replace("self.unchecked_open() and ", ""),
    ),
    "wired to the pilot's switch": (
        INTAKE,
        "unchecked=unchecked_alerts_gate(flags)",
        "unchecked=gate",
    ),
    "never wired": (INTAKE, "unchecked=unchecked_alerts_gate(flags)", "unchecked=None"),
    # The same deal once.
    "no memory": (DELIVERY, ALLOWED, "return self.unchecked_open()"),
    "a day of memory": (
        DELIVERY,
        "timedelta = timedelta(hours=6)",
        "timedelta = timedelta(hours=24)",
    ),
    "one second too long": (
        DELIVERY,
        "now - self._expiry[0][0] >= self.unchecked_window",
        "now - self._expiry[0][0] > self.unchecked_window",
    ),
    "one subscriber silences another": (
        DELIVERY,
        "for told in self._told.get(owner, ())",
        "for everyone in self._told.values() for told in everyone",
    ),
    "nothing expires": (
        DELIVERY,
        "while self._expiry and now",
        "while False and now",
    ),
    "cleaned only when an unchecked post comes": (
        DELIVERY,
        "        self._forget_expired(now)\n        self._told.setdefault",
        "        self._told.setdefault",
    ),
    "a key stays for who left": (
        DELIVERY,
        "            if not self._told[owner]:\n",
        "            if False:\n",
    ),
    "remembered while switched off": (
        DELIVERY,
        "        if not self.unchecked_open():\n            return  # switched off",
        "        if False:\n            return  # switched off",
    ),
    "a known repeat waits in the queue": (
        DELIVERY,
        "            if self._already_told(match.recipient, offer, engine.clock()):\n",
        "            if False:\n",
    ),
    "remembered before it was sent": (DELIVERY, SENT + REMEMBER, REMEMBER + SENT),
    "a checked alert is not remembered": (
        DELIVERY,
        REMEMBER,
        "                if match.offer.url is None:\n    " + REMEMBER,
    ),
    "a checked alert is silenced": (
        DELIVERY,
        "build, self._open, record)",
        "build, lambda: not self._already_told(match.recipient, offer, engine.clock()), record)",
    ),
    "the ordinary path takes an offer without a link": (
        DELIVERY,
        "        if offer.url is None:\n            return\n        link = offer.url.value\n",
        '        link = offer.url.value if offer.url else "https://example.com"\n',
    ),
    "one key for the two alerts of a post": (
        DELIVERY,
        'f"unchecked {match.recipient}"',
        '"subscriber-" + sha256(match.recipient.encode()).hexdigest()[:48]',
    ),
}
TEXT_DEFECTS = {
    # The same deal twice, or another product silenced.
    "price ignored": (OFFER, "int(one.price.amount) != int(other.price.amount)", "False"),
    "cents tell two deals apart": (
        OFFER,
        "int(one.price.amount) != int(other.price.amount)",
        "one.price.amount != other.price.amount",
    ),
    "market ignored": (OFFER, "one.market != other.market or ", ""),
    "only identical names": (OFFER, "(first <= second or second <= first)", "first == second"),
    "any shared word is enough": (
        OFFER,
        "(first <= second or second <= first)",
        "bool(first & second)",
    ),
    "only a longer name is the same": (
        OFFER,
        "first <= second or second <= first",
        "first <= second",
    ),
    "nameless offers are the same": (OFFER, "bool(first and second) and ", ""),
    # The price of another line of a list.
    "no list": (OFFER, "return offers > 1", "return False"),
    "every post is a list": (OFFER, "return offers > 1", "return offers > 0"),
    "the discount counts as a price": (OFFER, '_CONDITION_PRICE.sub("", line)', "line"),
    "one price serves every link": (
        OFFER,
        "            offers += 1\n            priced = False",
        "            offers += 1",
    ),
    # The address of the post.
    "any address is a post": (
        OFFER,
        "match = _POST_URL.fullmatch(url)",
        "match = _LINK.match(url)",
    ),
    "text after the address": (OFFER, "_POST_URL.fullmatch(url)", "_POST_URL.match(url)"),
    "private channel": (OFFER, "[A-Za-z][A-Za-z0-9_]{3,31}", "[A-Za-z][A-Za-z0-9_/]{0,31}"),
    "invitation": (OFFER, "match[1].lower() in _NOT_A_CHANNEL", "match[1] in ()"),
    # The affiliate link of someone else.
    "links kept": (OFFER, '_LINK.sub(" ", text)', "text"),
    "bare short link kept": (OFFER, 'rf"|(?:{_HOSTS})\\S*"', 'r""'),
    "link kept in the title": (
        FORMATTER,
        "title = without_links(match.offer.title)",
        "title = match.offer.title",
    ),
    "link kept in the coupon": (
        FORMATTER,
        'coupon = without_links(match.offer.coupon or "") or None',
        "coupon = match.offer.coupon",
    ),
    "link kept in the watch line": (
        FORMATTER,
        "self.subscriber_watch_line(replace(match, offer=offer))",
        "self.subscriber_watch_line(match)",
    ),
    "the post becomes the button": (
        FORMATTER,
        'link=None,\n            coupon=phrase(catalog, "coupon", coupon=coupon) if coupon',
        'link=post,\n            coupon=phrase(catalog, "coupon", coupon=coupon) if coupon',
    ),
    "a private post is sent without its address": (
        FORMATTER,
        '        if post is None:\n            raise ValueError("post_url must',
        '        if post == "":\n            raise ValueError("post_url must',
    ),
    "a checked offer said to be unchecked": (
        FORMATTER,
        "if match.offer.url is not None:",
        "if False:",
    ),
    # What the subscriber must read.
    "no unchecked warning": (
        FORMATTER,
        'warnings.append(phrase(catalog, "unchecked_offer"))',
        "pass",
    ),
    "no stale warning": (FORMATTER, "if now - offer.observed_at > STALE_AFTER:", "if False:"),
    "the price bug is not told": (
        FORMATTER,
        'warnings = [phrase(catalog, "price_bug_warning")] if price_bug else []\n        if now',
        "warnings = []\n        if now",
    ),
    "the seller is not mentioned": (TEXTS, "confira o modelo e o vendedor", "confira o modelo"),
    # The switch.
    "on by default": (
        GATE,
        "flags.is_enabled(FLAG_UNCHECKED_ALERTS, default=False)",
        "flags.is_enabled(FLAG_UNCHECKED_ALERTS, default=True)",
    ),
    "the switch is ignored": (
        GATE,
        "pilot() and flags.is_enabled(FLAG_UNCHECKED_ALERTS, default=False)",
        "pilot()",
    ),
    "on before PostHog answers": (
        FLAGS,
        "frozenset({FLAG_WATCH_CHAT, FLAG_UNCHECKED_ALERTS})",
        "frozenset({FLAG_WATCH_CHAT})",
    ),
    "open while the pilot is closed": (GATE, "flags is not None and pilot() and", "flags and"),
}


DEFECTS = {
    **{name: (APP_GUARDS, *defect) for name, defect in APP_DEFECTS.items()},
    **{name: (TEXT_GUARDS, *defect) for name, defect in TEXT_DEFECTS.items()},
}


def _run(tree: Path, guards: tuple[str, ...]) -> int:
    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("COV_", "COVERAGE")) and key != "PYTEST_ADDOPTS"
    }
    environment["PYTHONPATH"] = str(tree / "src")
    environment["PYTHONDONTWRITEBYTECODE"] = "1"  # a defect of the same size would reuse a .pyc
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
    copy = tmp_path_factory.mktemp("unchecked")
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    for name in ("src", "tests", "config"):
        shutil.copytree(ROOT / name, copy / name, ignore=ignore)
    shutil.copy(ROOT / "pyproject.toml", copy / "pyproject.toml")
    assert _run(copy, APP_GUARDS + TEXT_GUARDS) == 0, "the guard tests must pass without a defect"
    return copy


@pytest.mark.parametrize("name", list(DEFECTS))
def test_the_defect_is_caught(tree: Path, name: str) -> None:
    guards, module, before, after = DEFECTS[name]
    path = tree / "src" / "uirasu" / module
    original = path.read_text(encoding="utf-8")
    assert original.count(before) == 1, f"{before!r} must occur exactly once in {module}"
    path.write_text(original.replace(before, after), encoding="utf-8")
    try:
        assert _run(tree, guards) == 1
    finally:
        path.write_text(original, encoding="utf-8")
