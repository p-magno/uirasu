"""Tracked Link codes follow the Worker path contract (ADR 0090)."""

import re
from unittest.mock import patch

from uirasu.publishers.storefront import _tracked_link_code


def test_code_matches_worker_path() -> None:
    assert re.fullmatch(r"[A-Za-z0-9]{8}", _tracked_link_code())


def test_each_character_is_drawn_from_the_full_alphabet() -> None:
    draws = iter("0aA9zZ00")

    def draw(alphabet: str) -> str:
        assert (
            "".join(sorted(alphabet))
            == "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
        )
        return next(draws)

    with patch("uirasu.publishers.storefront.secrets.choice", side_effect=draw):
        assert _tracked_link_code() == "0aA9zZ00"
