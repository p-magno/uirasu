"""Optional enrichment.toml (ADRs 0020, 0025)."""

from decimal import Decimal
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

from uirasu.config.loader import _read_optional, _validate
from uirasu.gateway.ssrf import ApiScope, loopback_origin
from uirasu.ports.http_client import SsrfViolationError

ENRICHMENT_FILE = "enrichment.toml"


class _Settings(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, frozen=True, allow_inf_nan=False, hide_input_in_errors=True
    )


Usd = Annotated[str, Field(pattern=r"^[0-9]{1,8}(\.[0-9]{1,9})?$")]


class Price(_Settings):
    input: Usd
    output: Usd

    def cost(self, prompt: int, completion: int) -> Decimal:
        return (Decimal(self.input) * prompt + Decimal(self.output) * completion) / 1000000


class Routing(_Settings):
    strong: str | None = Field(default=None, pattern=r"\S", max_length=256)
    local_path: str | None = None
    local_threshold: float = Field(default=0.9, ge=0, le=1)
    escalation_threshold: float = Field(default=0.7, ge=0, le=1)
    ttl_seconds: int = Field(default=3600, gt=0)
    max_output: int = Field(default=256, gt=0, le=1000000)


class Budget(_Settings):
    daily_usd: Usd = "0"


class EnrichmentConfig(_Settings):
    routing: Routing = Routing()
    budget: Budget = Budget()
    prices: dict[str, Price] = Field(default_factory=dict)
    enabled: bool = False
    base_url: str = "http://127.0.0.1:11434/v1"
    model: str = Field(default="local-model", pattern=r"\S", max_length=256)
    key_env: str = Field(default="", pattern=r"^([A-Za-z_][A-Za-z0-9_]*)?$")
    timeout_seconds: float = Field(default=15, gt=0, le=120)
    queue_size: int = Field(default=64, gt=0)
    concurrency: int = Field(default=1, gt=0)
    pause_seconds: float = Field(default=60, gt=0)

    def validate_budget(self) -> None:
        remote = loopback_origin(self.base_url) is None
        cap = Decimal(self.budget.daily_usd)
        if remote and not cap:
            raise ValueError("Remote enrichment requires positive budget.daily_usd")
        if cap:
            for name in (self.model, self.routing.strong):
                if name and (
                    name not in self.prices
                    or min(Decimal(self.prices[name].input), Decimal(self.prices[name].output)) <= 0
                ):
                    raise ValueError(f"Missing positive prices for model {name}")

    @field_validator("base_url")
    @classmethod
    def endpoint(cls, url: str) -> str:
        try:
            ApiScope.parse(url, local_origin=loopback_origin(url))
        except (ValueError, SsrfViolationError):
            raise ValueError(
                "Expected an HTTPS or loopback endpoint with a plain path, "
                "without credentials, query or fragment."
            ) from None
        return url.rstrip("/")


def load_enrichment(directory: Path) -> EnrichmentConfig:
    name = ENRICHMENT_FILE
    return _validate(EnrichmentConfig, _read_optional(directory, name) or {}, name)
