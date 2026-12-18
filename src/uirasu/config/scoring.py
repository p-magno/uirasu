"""Offer Score weights and scales from ``scoring.toml`` (ADRs 0025, 0048 and 0059)."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field

from uirasu.config.loader import (
    ConfigError,
    Identifier,
    Percent,
    PositiveDecimal,
    _Model,
    _read,
    _validate,
)
from uirasu.domain.offer_score import ScoreRules, ScoreWeights

SCORING_FILE = "scoring.toml"


class _Weights(_Model):
    discount: Percent
    seller_reliability: Percent
    commission_rate: Percent
    community_signal: Percent
    store: Percent


class _FullAtPercent(_Model):
    full_at_percent: PositiveDecimal


class _Seller(_Model):
    verified: Percent
    caution: Percent


class _Community(_Model):
    full_at_comments: int = Field(ge=1, strict=True)


class _Store(_Model):
    points: dict[Identifier, Percent] = Field(default_factory=dict)


class _ScoringFile(_Model):
    weights: _Weights
    discount: _FullAtPercent
    seller_reliability: _Seller
    commission_rate: _FullAtPercent
    community_signal: _Community
    store: _Store = Field(default_factory=_Store)


def load_score_rules(directory: str | Path) -> ScoreRules:
    """Read and validate ``scoring.toml``; every section but ``store`` is required."""
    name = SCORING_FILE
    config = _validate(_ScoringFile, _read(Path(directory), name), name)
    try:
        return ScoreRules(
            weights=ScoreWeights(**config.weights.model_dump()),
            discount_full_at=config.discount.full_at_percent,
            verified_points=config.seller_reliability.verified,
            caution_points=config.seller_reliability.caution,
            commission_full_at=config.commission_rate.full_at_percent,
            community_full_at=config.community_signal.full_at_comments,
            store_points=config.store.points,
        )
    except ValueError as exc:
        raise ConfigError(f"{name}: {exc}") from exc
