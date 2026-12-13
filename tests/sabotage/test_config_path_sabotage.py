"""Sabotage tests: hand-made attempts to make the config loader read outside its folder (#158).

Each case points one configuration file somewhere else; every one must be refused.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from uirasu.config import ConfigError, load_config

EXAMPLES = Path(__file__).resolve().parents[2] / "config" / "examples"


def _copy(tmp_path: Path) -> Path:
    target = tmp_path / "config"
    shutil.copytree(EXAMPLES, target)
    (target / "routing.toml").unlink()
    return target


def _absolute_outside(config: Path, tmp_path: Path) -> None:
    outside = tmp_path / "elsewhere" / "routing.toml"
    outside.parent.mkdir()
    shutil.copy(EXAMPLES / "routing.toml", outside)
    (config / "routing.toml").symlink_to(outside)


def _relative_dot_dot(config: Path, tmp_path: Path) -> None:
    shutil.copy(EXAMPLES / "routing.toml", tmp_path / "routing.toml")
    (config / "routing.toml").symlink_to(Path("..") / "routing.toml")


def _subfolder(config: Path, tmp_path: Path) -> None:
    (config / "sub").mkdir()
    shutil.copy(EXAMPLES / "routing.toml", config / "sub" / "routing.toml")
    (config / "routing.toml").symlink_to(config / "sub" / "routing.toml")


def _chain_of_links(config: Path, tmp_path: Path) -> None:
    outside = tmp_path / "routing.toml"
    shutil.copy(EXAMPLES / "routing.toml", outside)
    (config / "hop.toml").symlink_to(outside)
    (config / "routing.toml").symlink_to(config / "hop.toml")


def _system_file(config: Path, tmp_path: Path) -> None:
    (config / "routing.toml").symlink_to(Path(os.devnull))


TRICKS = [_absolute_outside, _relative_dot_dot, _subfolder, _chain_of_links, _system_file]


@pytest.mark.sabotage
@pytest.mark.parametrize("trick", TRICKS, ids=lambda f: f.__name__.strip("_"))
def test_every_escape_is_refused(tmp_path: Path, trick: Callable[[Path, Path], None]) -> None:
    config = _copy(tmp_path)
    trick(config, tmp_path)
    with pytest.raises(ConfigError, match=r"^routing\.toml: (points outside|not a regular file)"):
        load_config(config)
