"""Defects planted in the StorefrontPublisher (#142, ADR 0110): each one must be caught.

They cover what makes the push safe: the signature over everything the contract says, a new nonce
and time for each attempt, the secret out of every error, no redirect with a signed body, nothing
private or ended on the public page, one Offer per alert, and revisions that only grow.
"""

import os
from pathlib import Path

import pytest
import test_domain_sabotage as harness

pytestmark = [
    pytest.mark.sabotage,
    pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="mutmut plants its own defects"),
]
SOURCE = "src/uirasu/adapters/storefront_publisher.py"
# Only fixed examples guard the defects: a random one could miss a defect in some runs.
GUARDS = ("tests/integration/test_storefront_publisher.py",)


def defect(name: str, before: str, after: str) -> harness.Defect:
    return harness.Defect(name, SOURCE, before, after, GUARDS)


DEFECTS = [
    defect(
        "the signature leaves the body out",
        "str(timestamp), nonce, digest])",
        "str(timestamp), nonce])",
    ),
    defect("the signature leaves the path out", '"POST", PUSH_PATH, str(', '"POST", str('),
    defect(
        "the signature leaves the time out", "PUSH_PATH, str(timestamp), nonce", "PUSH_PATH, nonce"
    ),
    defect(
        "the nonce is the same in every attempt",
        "nonce=secrets.token_hex(16)",
        "nonce=publication.id[3:]",
    ),
    defect(
        "the secret shows in the error of a bad one",
        'f"{STOREFRONT_SECRET_ENV} must be set to at least',
        'f"{STOREFRONT_SECRET_ENV} {secret!r} must be set to at least',
    ),
    defect(
        "the secret shows in the error of the page",
        "_Fault.TRANSIENT, str(error))",
        '_Fault.TRANSIENT, f"{error} {self._secret!r}")',
    ),
    defect("a short secret is accepted", "MIN_SECRET_LENGTH = 32", "MIN_SECRET_LENGTH = 1"),
    defect(
        "the ended phrase of an Offer is sent",
        "for text in message.details if text not in self._ended]",
        "for text in message.details]",
    ),
    defect(
        "the ended phrase of a Coupon is sent",
        "for text in message.warnings if text not in self._ended]",
        "for text in message.warnings]",
    ),
    defect("a personal Destination is accepted", "if destination.is_personal:", "if False:"),
    defect(
        "a personal alert is published",
        "if message.kind not in _PUBLIC_KINDS:",
        "if False:",
    ),
    defect(
        "the revision follows a clock that steps back",
        "max(self._last_revision + 1, (now - _EPOCH) // _MICROSECOND)",
        "(now - _EPOCH) // _MICROSECOND",
    ),
    defect(
        "the revision restarts with the process",
        "max(self._last_revision + 1, (now - _EPOCH) // _MICROSECOND)",
        "self._last_revision + 1",
    ),
    defect(
        "a retry puts a second Offer on the page",
        "push = self._take_unresolved(alert)",
        "push = None",
    ),
    defect(
        "the retry of an old edit gets a new revision",
        "push = self._take_unresolved_edit(publication, message)",
        "push = None",
    ),
    defect(
        "an equal later edit is taken for a retry",
        "if attempt.message is message and",
        "if attempt.message == message and",
    ),
    defect(
        "a new alert takes the identity of another one",
        "if attempt.alert == alert and now",
        "if now",
    ),
    defect(
        "two alerts share one unresolved identity",
        "                self._unresolved.remove(attempt)\n",
        "",
    ),
    defect(
        "a redirect takes the signed body to another host",
        "RedirectPolicy(max_hops=0)",
        "RedirectPolicy(max_hops=5)",
    ),
    defect("the gateway repeats a signed request", "max_retries=0", "max_retries=2"),
    defect(
        "an edit loses the code of its Tracked Link",
        '"code": publication.code}',
        '"code": _new_code()}',
    ),
    defect(
        "a wrong secret is skipped like a bad message",
        "if status in {400, 413}:",
        "if status in {400, 401, 413}:",
    ),
    defect(
        "any 200 counts as a delivery",
        'response.status == 200 and answer.get("status") in {"applied", "stale"}',
        "response.status == 200",
    ),
    defect(
        "a credential of the target shows in the error",
        "target must be the https base URL",
        "target {destination.target} must be the https base URL",
    ),
    defect(
        "a link off the contract is sent",
        "if message.link is not None and not _HTTPS_URL.search(message.link):",
        "if False:",
    ),
    defect(
        "a body over the limit is sent",
        "if len(body) > MAX_BODY_BYTES:",
        "if len(body.decode()) > MAX_BODY_BYTES:",
    ),
]


def test_control(tmp_path: Path) -> None:
    harness._copy_tree(tmp_path)
    result = harness._run_guards(tmp_path, GUARDS)
    assert result.returncode == 0, harness._tail(result)


@pytest.mark.parametrize("planted", DEFECTS, ids=[d.name for d in DEFECTS])
def test_caught(planted: harness.Defect, tmp_path: Path) -> None:
    harness.test_defect_is_caught(planted, tmp_path)
