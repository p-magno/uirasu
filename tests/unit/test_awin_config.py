"""Unit tests for the Awin Source configuration (awin.toml) and token loader (#41, ADR 0040)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from uirasu.config.awin import (
    AWIN_CONFIG_ENV,
    AWIN_TOKEN_ENV,
    AWIN_TOKEN_FILE_ENV,
    AwinConfig,
    load_awin_config,
    load_awin_token,
)
from uirasu.config.loader import ConfigError
from uirasu.domain.money import MARKET_BR

pytestmark = pytest.mark.unit

EXAMPLE = Path(__file__).resolve().parents[2] / "config" / "examples" / "awin.toml"

VALID = """
[[sources]]
source = "awin-br"
publisher_id = "123456"
market = "BR"

[[sources]]
source = "awin-hw"
enabled = true
publisher_id = "987654"
market = "BR"
advertiser_ids = [17729, 25001]
poll_minutes = 30
"""


def _write(tmp_path: Path, text: str, name: str = "awin.toml") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


class TestAwinConfig:
    """Validation of awin.toml follows ADR 0040 and defaults to disabled."""

    def test_valid_file_defaults_to_disabled(self, tmp_path: Path) -> None:
        config = load_awin_config(_write(tmp_path, VALID))
        assert isinstance(config, AwinConfig)
        defaulted = config.for_source("awin-br")
        assert defaulted.enabled is False
        assert defaulted.publisher_id == "123456"
        assert defaulted.market == MARKET_BR
        assert defaulted.advertiser_ids == ()
        assert defaulted.poll_minutes == 60

        explicit = config.for_source("awin-hw")
        assert explicit.enabled is True
        assert explicit.publisher_id == "987654"
        assert explicit.advertiser_ids == (17729, 25001)
        assert explicit.poll_minutes == 30

    def test_example_file_loads_and_starts_disabled(self) -> None:
        config = load_awin_config(EXAMPLE)
        assert config.sources
        assert all(source.enabled is False for source in config.sources)

    def test_unknown_source_names_known_ones(self, tmp_path: Path) -> None:
        config = load_awin_config(_write(tmp_path, VALID))
        with pytest.raises(
            ConfigError, match=r"no Awin entry for Source 'other'.*awin-br, awin-hw"
        ):
            config.for_source("other")

    @pytest.mark.parametrize(
        ("text", "message"),
        [
            (VALID.replace("publisher_id =", "publisher =", 1), r"sources\[0\]\.publisher"),
            (VALID.replace('"123456"', '"abc"'), "publisher_id"),
            (VALID.replace('"123456"', '"0123"'), "publisher_id"),
            (VALID.replace('market = "BR"', 'market = "XX"', 1), r"sources\[0\]\.market"),
            (VALID.replace('"awin-hw"', '"awin-br"'), "twice"),
            (VALID.replace("enabled = true", 'enabled = "true"'), "enabled"),
            (VALID.replace("poll_minutes = 30", "poll_minutes = 0"), "poll_minutes"),
            (VALID.replace("poll_minutes = 30", "poll_minutes = 1441"), "poll_minutes"),
            (VALID.replace("[17729, 25001]", "[17729, 17729]"), "duplicate"),
            (VALID.replace("[17729, 25001]", "[0]"), "advertiser_ids"),
            (VALID.replace("[17729, 25001]", str(list(range(1, 52)))), "advertiser_ids"),
            (VALID.replace('"awin-br"', '"Awin BR"'), r"sources\[0\]\.source"),
            ("sources = []", "sources"),
            ("[[sources", "invalid TOML"),
        ],
    )
    def test_invalid_files_stop_with_file_and_key(
        self, tmp_path: Path, text: str, message: str
    ) -> None:
        with pytest.raises(ConfigError, match=message) as error:
            load_awin_config(_write(tmp_path, text))
        assert str(error.value).startswith("awin.toml")

    def test_missing_file_is_named(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match=r"awin\.toml: file not found"):
            load_awin_config(tmp_path / "awin.toml")

    def test_refuses_more_than_max_sources(self, tmp_path: Path) -> None:
        entries = "\n".join(
            f'[[sources]]\nsource = "awin-{index}"\npublisher_id = "123456"\nmarket = "BR"\n'
            for index in range(51)
        )
        with pytest.raises(ConfigError, match="sources") as error:
            load_awin_config(_write(tmp_path, entries))
        assert str(error.value).startswith("awin.toml")

    def test_refuses_oversized_config_file(self, tmp_path: Path) -> None:
        padding = "# " + ("a" * 300_000) + "\n"
        with pytest.raises(ConfigError, match="too large") as error:
            load_awin_config(_write(tmp_path, VALID + padding))
        assert str(error.value).startswith("awin.toml")

    def test_symlink_outside_folder_is_refused(self, tmp_path: Path) -> None:
        shared = tmp_path / "shared"
        shared.mkdir()
        outside = _write(shared, VALID)
        own = tmp_path / "own"
        own.mkdir()
        (own / outside.name).symlink_to(outside)
        with pytest.raises(ConfigError, match=r"points outside the configuration folder"):
            load_awin_config(own / outside.name)

    def test_env_constant_names_match_contract(self) -> None:
        assert AWIN_CONFIG_ENV == "UIRASU_AWIN"
        assert AWIN_TOKEN_ENV == "AWIN_API_TOKEN"  # noqa: S105
        assert AWIN_TOKEN_FILE_ENV == "AWIN_API_TOKEN_FILE"  # noqa: S105


class TestAwinToken:
    """The Awin API token comes only from env or a mode-0600 file and never leaks in errors."""

    def test_reads_token_from_environment(self) -> None:
        loaded = load_awin_token({AWIN_TOKEN_ENV: "  synthetic-value  "})
        assert loaded == "synthetic-value"

    def test_reads_token_from_mode_0600_file(self, tmp_path: Path) -> None:
        secret_file = tmp_path / "awin.token"
        secret_file.write_text("synthetic-file-token\n", encoding="utf-8")
        os.chmod(secret_file, 0o600)
        assert load_awin_token({AWIN_TOKEN_FILE_ENV: str(secret_file)}) == "synthetic-file-token"

    def test_reads_from_os_environ_when_environ_omitted(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(AWIN_TOKEN_ENV, "synthetic-env-token")
        monkeypatch.delenv(AWIN_TOKEN_FILE_ENV, raising=False)
        assert load_awin_token() == "synthetic-env-token"

    def test_refuses_when_neither_source_is_set(self) -> None:
        with pytest.raises(ConfigError, match=f"{AWIN_TOKEN_ENV}.*{AWIN_TOKEN_FILE_ENV}"):
            load_awin_token({})

    def test_refuses_when_both_env_and_file_are_set(self, tmp_path: Path) -> None:
        secret_file = tmp_path / "awin.token"
        secret_file.write_text("file-secret\n", encoding="utf-8")
        os.chmod(secret_file, 0o600)
        with pytest.raises(ConfigError, match="only one") as error:
            load_awin_token(
                {
                    AWIN_TOKEN_ENV: "env-secret-value",
                    AWIN_TOKEN_FILE_ENV: str(secret_file),
                }
            )
        assert "env-secret-value" not in str(error.value)
        assert "file-secret" not in str(error.value)

    @pytest.mark.parametrize(
        "bad_token",
        [
            "line1\nline2",
            "has\rcarriage",
            "tab\tvalue",
            "a\x00b",
            "\x1fleading-us",
            "trailing-rs\x1e",
            "leading-nel\x85",
            "\x85trailing-nel",
            "mid\x85nel",
        ],
    )
    def test_refuses_control_characters_without_leaking_token(self, bad_token: str) -> None:
        with pytest.raises(ConfigError, match="control characters") as error:
            load_awin_token({AWIN_TOKEN_ENV: bad_token})
        assert bad_token not in str(error.value)
        assert "line1" not in str(error.value)
        assert "leading" not in str(error.value)
        assert "trailing" not in str(error.value)

    def test_refuses_oversized_env_token_without_leaking_value(self) -> None:
        oversized = "secret-" + ("x" * 4096)
        with pytest.raises(ConfigError, match="too large") as error:
            load_awin_token({AWIN_TOKEN_ENV: oversized})
        assert "secret-" not in str(error.value)
        assert oversized not in str(error.value)

    @pytest.mark.parametrize("blank_token", ["\u00a0", "\u2003", " \u00a0 \u2003 \n"])
    def test_refuses_unicode_whitespace_only_token_as_empty(self, blank_token: str) -> None:
        with pytest.raises(ConfigError, match=f"{AWIN_TOKEN_ENV} is empty"):
            load_awin_token({AWIN_TOKEN_ENV: blank_token})

    def test_refuses_isolated_surrogate_token_without_leaking_value(self) -> None:
        bad = "secret-\ud800-leak"
        with pytest.raises(ConfigError, match="UTF-8") as error:
            load_awin_token({AWIN_TOKEN_ENV: bad})
        assert "secret-" not in str(error.value)
        assert "leak" not in str(error.value)
        assert error.value.__cause__ is None
        assert error.value.__suppress_context__ is True

    def test_refuses_whitespace_only_env_or_file_and_both_set_with_whitespace(
        self, tmp_path: Path
    ) -> None:
        secret_file = tmp_path / "awin.token"
        secret_file.write_text("file-secret\n", encoding="utf-8")
        os.chmod(secret_file, 0o600)

        with pytest.raises(ConfigError, match="only one") as error:
            load_awin_token(
                {
                    AWIN_TOKEN_ENV: "   ",
                    AWIN_TOKEN_FILE_ENV: str(secret_file),
                }
            )
        assert "file-secret" not in str(error.value)

        with pytest.raises(ConfigError, match=f"{AWIN_TOKEN_ENV} is empty"):
            load_awin_token({AWIN_TOKEN_ENV: "   "})

        with pytest.raises(ConfigError, match=f"{AWIN_TOKEN_FILE_ENV} is empty"):
            load_awin_token({AWIN_TOKEN_FILE_ENV: "   "})

        with pytest.raises(ConfigError, match=f"{AWIN_TOKEN_ENV}.*{AWIN_TOKEN_FILE_ENV}"):
            load_awin_token({AWIN_TOKEN_ENV: "", AWIN_TOKEN_FILE_ENV: ""})

    def test_refuses_fifo_token_file_without_blocking(self, tmp_path: Path) -> None:
        if not hasattr(os, "mkfifo"):
            pytest.skip("FIFO not supported on this platform")
        fifo = tmp_path / "awin.fifo"
        os.mkfifo(fifo, 0o600)
        os.chmod(fifo, 0o600)
        with pytest.raises(ConfigError, match="regular file"):
            load_awin_token({AWIN_TOKEN_FILE_ENV: str(fifo)})

    @pytest.mark.parametrize("mode", [0o644, 0o640, 0o604, 0o660, 0o700, 0o400])
    def test_refuses_token_file_whose_mode_is_not_0600(self, tmp_path: Path, mode: int) -> None:
        secret_file = tmp_path / "awin.token"
        secret_file.write_text("do-not-leak-me\n", encoding="utf-8")
        os.chmod(secret_file, mode)
        with pytest.raises(ConfigError, match="0600") as error:
            load_awin_token({AWIN_TOKEN_FILE_ENV: str(secret_file)})
        assert "do-not-leak-me" not in str(error.value)

    def test_refuses_symlink_token_file(self, tmp_path: Path) -> None:
        target = tmp_path / "real.token"
        target.write_text("real-secret\n", encoding="utf-8")
        os.chmod(target, 0o600)
        link = tmp_path / "link.token"
        link.symlink_to(target)
        with pytest.raises(ConfigError, match="regular file") as error:
            load_awin_token({AWIN_TOKEN_FILE_ENV: str(link)})
        assert "real-secret" not in str(error.value)

    def test_refuses_missing_or_directory_or_empty_or_oversized_or_non_utf8_token_file(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(ConfigError, match="could not open"):
            load_awin_token({AWIN_TOKEN_FILE_ENV: str(tmp_path / "missing.token")})

        directory = tmp_path / "dir"
        directory.mkdir()
        os.chmod(directory, 0o600)
        try:
            with pytest.raises(ConfigError, match="regular file"):
                load_awin_token({AWIN_TOKEN_FILE_ENV: str(directory)})
        finally:
            os.chmod(directory, 0o700)

        empty = tmp_path / "empty.token"
        empty.write_text("   \n", encoding="utf-8")
        os.chmod(empty, 0o600)
        with pytest.raises(ConfigError, match="empty"):
            load_awin_token({AWIN_TOKEN_FILE_ENV: str(empty)})

        huge = tmp_path / "huge.token"
        huge.write_text("x" * 5000, encoding="utf-8")
        os.chmod(huge, 0o600)
        with pytest.raises(ConfigError, match="too large"):
            load_awin_token({AWIN_TOKEN_FILE_ENV: str(huge)})

        binary = tmp_path / "binary.token"
        binary.write_bytes(b"\xff\xfe\xfd")
        os.chmod(binary, 0o600)
        with pytest.raises(ConfigError, match="UTF-8"):
            load_awin_token({AWIN_TOKEN_FILE_ENV: str(binary)})

    @pytest.mark.parametrize(
        ("target", "attr", "value"),
        [
            (sys, "platform", "win32"),
            (os, "name", "nt"),
        ],
    )
    def test_refuses_token_file_on_windows_without_leaking_path_or_secret(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        target: object,
        attr: str,
        value: str,
    ) -> None:
        secret_dir = tmp_path / "private-windows-dir"
        secret_dir.mkdir()
        secret_file = secret_dir / "awin-secret.token"
        secret_file.write_text("super-secret-windows-token\n", encoding="utf-8")
        os.chmod(secret_file, 0o600)

        monkeypatch.setattr(target, attr, value)

        with pytest.raises(
            ConfigError,
            match=rf"{AWIN_TOKEN_FILE_ENV}.*Windows.*0600.*{AWIN_TOKEN_ENV}",
        ) as error:
            load_awin_token({AWIN_TOKEN_FILE_ENV: str(secret_file)})

        message = str(error.value)
        assert "private-windows-dir" not in message
        assert "awin-secret.token" not in message
        assert str(secret_file) not in message
        assert "super-secret-windows-token" not in message

    @pytest.mark.parametrize(
        ("target", "attr", "value"),
        [
            (sys, "platform", "win32"),
            (os, "name", "nt"),
        ],
    )
    def test_allows_env_token_and_guides_to_env_when_unset_on_windows(
        self,
        monkeypatch: pytest.MonkeyPatch,
        target: object,
        attr: str,
        value: str,
    ) -> None:
        monkeypatch.setattr(target, attr, value)

        assert load_awin_token({AWIN_TOKEN_ENV: "  win-env-token  "}) == "win-env-token"

        with pytest.raises(ConfigError, match=AWIN_TOKEN_ENV) as error:
            load_awin_token({})
        assert AWIN_TOKEN_FILE_ENV not in str(error.value)

    def test_posix_keeps_strict_mode_0600_enforcement(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(sys, "platform", "linux")
        monkeypatch.setattr(os, "name", "posix")

        secret_file = tmp_path / "awin.token"
        secret_file.write_text("posix-secret-value\n", encoding="utf-8")
        os.chmod(secret_file, 0o644)
        with pytest.raises(ConfigError, match="0600") as error:
            load_awin_token({AWIN_TOKEN_FILE_ENV: str(secret_file)})
        assert "posix-secret-value" not in str(error.value)

        os.chmod(secret_file, 0o600)
        assert load_awin_token({AWIN_TOKEN_FILE_ENV: str(secret_file)}) == "posix-secret-value"
