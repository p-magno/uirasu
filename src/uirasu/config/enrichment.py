"""Optional enrichment.toml (ADRs 0020, 0025)."""

from pathlib import Path
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from uirasu.config.loader import _read_optional, _validate
from uirasu.gateway.ssrf import check_url, loopback_origin
from uirasu.ports.http_client import SsrfViolationError


ENRICHMENT_FILE = "enrichment.toml"


class EnrichmentConfig(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, frozen=True, allow_inf_nan=False, hide_input_in_errors=True
    )
    enabled: bool = False
    base_url: str = "http://127.0.0.1:11434/v1"
    model: str = Field(default="local-model", pattern=r"\S", max_length=256)
    key_env: str = Field(default="", pattern=r"^([A-Za-z_][A-Za-z0-9_]*)?$")
    timeout_seconds: float = Field(default=15, gt=0, le=120)
    queue_size: int = Field(default=64, gt=0)
    concurrency: int = Field(default=1, gt=0)
    pause_seconds: float = Field(default=60, gt=0)

    @field_validator("base_url")
    @classmethod
    def endpoint(cls, url: str) -> str:
        try:
            origin = loopback_origin(url)
            check_url(url, local_origin=origin)
            if not origin and urlsplit(url).scheme != "https":
                raise ValueError
            if "?" in url or "#" in url:
                raise ValueError
        except (ValueError, SsrfViolationError):
            raise ValueError(
                "Expected an HTTPS or loopback endpoint without credentials, query or fragment."
            ) from None
        return url.rstrip("/")


def load_enrichment(directory: Path) -> EnrichmentConfig:
    name = ENRICHMENT_FILE
    return _validate(EnrichmentConfig, _read_optional(directory, name) or {}, name)
