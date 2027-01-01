"""TOML configuration loader and edge validation (ADR 0001, ADR 0013, ADR 0025).

The engine's rules live in one TOML file per subject inside one directory:

- ``niches.toml``: the Niche taxonomy (ADR 0008);
- ``sellers.toml``: Seller Reliability floors per retailer (ADR 0005);
- ``curated.toml``: Curated Items for resale (ADR 0004);
- ``routing.toml``: Destinations, Routing Rules, and the Great Deal policy (ADR 0006, ADR 0010,
  ADR 0030);
- ``sources.toml``: the per-Source republication policy (ADR 0006, ADR 0044);
- ``classification.toml``: Promotion vs. Possible Price Bug triggers (ADR 0005).

Files are parsed with the standard-library ``tomllib`` and validated with Pydantic v2, which is
allowed here because this module is an adapter at the edge (ADR 0013). Every problem stops loading
with a ``ConfigError`` naming the file and the key. Unknown keys are refused, so a typo never
silently disables a rule, and amounts are written as strings so they stay exact ``Decimal`` values.
"""

from __future__ import annotations

import tomllib
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated, Any, Literal, TypeVar

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StringConstraints,
    ValidationError,
    model_validator,
)

from uirasu.domain.anomaly import AnomalyRules
from uirasu.domain.classification import PerkKind, PriceBugRules, PriceHistoryRules
from uirasu.domain.great_deal import (
    CommunitySignalRules,
    GreatDealPolicy,
    PriceDropRules,
    TargetPrice,
)
from uirasu.domain.money import InvalidMarketError, Market, Money
from uirasu.domain.niche import Niche, RuleNicheClassifier
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.domain.resale import CuratedItem
from uirasu.domain.routing import (
    AlertKind,
    Destination,
    DestinationKind,
    Router,
    RoutingRule,
    mixed_audience,
)
from uirasu.domain.seller import SellerThresholds
from uirasu.domain.watch import WatchRule

__all__ = [
    "CONFIG_FILES",
    "OPTIONAL_CONFIG_FILES",
    "ConfigError",
    "CuratedItemConfig",
    "DestinationConfig",
    "NicheConfig",
    "PriceBugConfig",
    "RetailerSellerPolicy",
    "RoutingRuleConfig",
    "SellerFloors",
    "SellersConfig",
    "SourcePolicyConfig",
    "UirasuConfig",
    "WatchRuleConfig",
    "load_config",
]

CONFIG_FILES = (
    "niches.toml",
    "sellers.toml",
    "curated.toml",
    "routing.toml",
    "sources.toml",
    "classification.toml",
)
OPTIONAL_CONFIG_FILES = ("watches.toml",)
ANY_NICHE = "*"


class ConfigError(ValueError):
    """Raised when the configuration directory is missing a file or holds invalid values."""


def _exact_decimal(value: object) -> Decimal:
    if isinstance(value, bool | float):
        raise ValueError(
            'write amounts and percentages as strings (for example "450.00") so they stay exact'
        )
    if isinstance(value, Decimal):
        number = value
    elif isinstance(value, int):
        return Decimal(value)
    elif isinstance(value, str):
        try:
            number = Decimal(value.strip())
        except InvalidOperation:
            raise ValueError(f"not a decimal number: {value!r}") from None
    else:
        raise ValueError(f"expected a decimal string, got {type(value).__name__}")
    if not number.is_finite():
        raise ValueError(f"not a finite decimal number: {value!r}")
    return number


def _market(value: object) -> Market:
    if isinstance(value, Market):
        return value
    if not isinstance(value, str):
        raise ValueError(f"expected a market code such as 'BR', got {type(value).__name__}")
    try:
        return Market.for_country(value)
    except InvalidMarketError as exc:
        raise ValueError(str(exc)) from None


def _product_key(value: object) -> ProductKey:
    if isinstance(value, ProductKey):
        return value
    if not isinstance(value, str) or ":" not in value:
        raise ValueError("expected 'native:<retailer>:<id>' or 'title:<signature>'")
    kind, _, key = value.partition(":")
    try:
        return ProductKey(ProductKeyKind(kind), key)
    except ValueError as exc:  # ProductKeyError is a ValueError, and so is an unknown kind
        raise ValueError(f"invalid product key {value!r}: {exc}") from None


ExactDecimal = Annotated[Decimal, BeforeValidator(_exact_decimal)]
NonNegativeDecimal = Annotated[ExactDecimal, Field(ge=0)]
PositiveDecimal = Annotated[ExactDecimal, Field(gt=0)]
Percent = Annotated[ExactDecimal, Field(ge=0, le=100)]
Rating = Annotated[ExactDecimal, Field(ge=0, le=5)]
NonNegativeInt = Annotated[StrictInt, Field(ge=0)]
Identifier = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")]
# One type (not a union) so an error points at the key itself, not at Pydantic's union branches.
NicheReference = Annotated[str, StringConstraints(pattern=r"^(?:\*|[a-z0-9][a-z0-9_-]{0,63})$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
MarketField = Annotated[Market, BeforeValidator(_market)]
ProductKeyField = Annotated[ProductKey, BeforeValidator(_product_key)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)


def _require_unique(ids: Iterable[str], where: str, what: str) -> None:
    """Fail on the second occurrence, naming its position (``niches[1].id``)."""
    seen: set[str] = set()
    for index, item_id in enumerate(ids):
        if item_id in seen:
            raise ValueError(f"{where}[{index}].id: duplicate {what} id {item_id!r}")
        seen.add(item_id)


class NicheConfig(_Model):
    """One Niche rule: matching keywords or brands, minus exclusions."""

    id: Identifier
    name: Text
    priority: StrictInt = 0
    keywords: tuple[Text, ...] = ()
    brands: tuple[Text, ...] = ()
    exclusions: tuple[Text, ...] = ()
    combo_keywords: tuple[Text, ...] = ()

    @model_validator(mode="after")
    def _is_a_valid_domain_niche(self) -> NicheConfig:
        # The domain Niche holds the rules (reserved id, phrases with letters or digits, no
        # one-character rules); building it here reports a problem with the file and key.
        self.to_niche()
        return self

    def to_niche(self) -> Niche:
        """The domain Niche for this entry."""
        return Niche(
            id=self.id,
            name=self.name,
            keywords=self.keywords,
            brands=self.brands,
            exclusions=self.exclusions,
            priority=self.priority,
            combo_keywords=self.combo_keywords,
        )


class _NichesFile(_Model):
    niches: tuple[NicheConfig, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique(self) -> _NichesFile:
        _require_unique((n.id for n in self.niches), "niches", "niche")
        return self


class SellerFloors(_Model):
    """Default floors a seller's structured metrics must reach to be ``verified``."""

    min_rating: Rating | None = None
    min_sales: NonNegativeInt | None = None
    official_store_is_verified: StrictBool = True


class RetailerSellerPolicy(_Model):
    """Per-retailer first-party sellers and floors; unset floors fall back to the defaults."""

    id: Identifier
    first_party_sellers: tuple[Text, ...] = ()
    min_rating: Rating | None = None
    min_sales: NonNegativeInt | None = None
    official_store_is_verified: StrictBool | None = None


class SellersConfig(_Model):
    """The whole ``sellers.toml``: defaults plus per-retailer policies."""

    defaults: SellerFloors
    retailers: tuple[RetailerSellerPolicy, ...] = ()

    @model_validator(mode="after")
    def _unique(self) -> SellersConfig:
        _require_unique((r.id for r in self.retailers), "retailers", "retailer")
        return self

    def floors_for(self, retailer: str | None) -> SellerFloors:
        """Effective floors for a retailer: its own values over the defaults."""
        policy = next((r for r in self.retailers if r.id == retailer), None)
        if policy is None:
            return self.defaults
        return SellerFloors(
            min_rating=self.defaults.min_rating if policy.min_rating is None else policy.min_rating,
            min_sales=self.defaults.min_sales if policy.min_sales is None else policy.min_sales,
            official_store_is_verified=(
                self.defaults.official_store_is_verified
                if policy.official_store_is_verified is None
                else policy.official_store_is_verified
            ),
        )

    def first_party_sellers(self, retailer: str | None) -> tuple[str, ...]:
        """Sellers that count as the retailer itself (always ``verified``)."""
        policy = next((r for r in self.retailers if r.id == retailer), None)
        return () if policy is None else policy.first_party_sellers

    def thresholds_for(self, retailer: str | None) -> SellerThresholds:
        """The domain thresholds Seller Reliability uses for a retailer (#21)."""
        floors = self.floors_for(retailer)
        return SellerThresholds(
            first_party_sellers=frozenset(self.first_party_sellers(retailer)),
            min_rating=floors.min_rating,
            min_sales=floors.min_sales,
            official_store_is_verified=floors.official_store_is_verified,
        )


class CuratedItemConfig(_Model):
    """A Curated Item: product keys, expected resale value, costs, and minimum Net Margin."""

    id: Identifier
    name: Text
    market: MarketField
    product_keys: tuple[ProductKeyField, ...] = Field(min_length=1)
    expected_resale_price: PositiveDecimal
    shipping_cost: NonNegativeDecimal = Decimal(0)
    marketplace_fee_percent: Percent = Decimal(0)
    marketplace_fee_fixed: NonNegativeDecimal = Decimal(0)
    min_net_margin: NonNegativeDecimal | None = None
    min_net_margin_percent: NonNegativeDecimal | None = None

    @model_validator(mode="after")
    def _has_a_margin_floor(self) -> CuratedItemConfig:
        if self.min_net_margin is None and self.min_net_margin_percent is None:
            raise ValueError(
                f"curated item {self.id!r} needs min_net_margin and/or min_net_margin_percent"
            )
        return self

    def to_item(self) -> CuratedItem:
        """The domain Curated Item, with amounts in the market currency (#23)."""
        currency = self.market.currency

        def money(amount: Decimal) -> Money:
            return Money(amount, currency)

        return CuratedItem(
            id=self.id,
            name=self.name,
            market=self.market,
            product_keys=frozenset(self.product_keys),
            expected_resale_price=money(self.expected_resale_price),
            shipping_cost=money(self.shipping_cost),
            marketplace_fee_percent=self.marketplace_fee_percent,
            marketplace_fee_fixed=money(self.marketplace_fee_fixed),
            min_net_margin=None if self.min_net_margin is None else money(self.min_net_margin),
            min_net_margin_percent=self.min_net_margin_percent,
        )


class AnomalyConfig(_Model):
    """The historical anomaly half of the resale radar (ADR 0004): thresholds and lookback."""

    min_drop_percent: Annotated[ExactDecimal, Field(gt=0, lt=100)]
    min_samples: Annotated[StrictInt, Field(ge=1)]
    lookback_days: Annotated[StrictInt, Field(ge=1, le=3650)] = 90

    def to_rules(self) -> AnomalyRules:
        return AnomalyRules(min_drop_percent=self.min_drop_percent, min_samples=self.min_samples)


class _CuratedFile(_Model):
    items: tuple[CuratedItemConfig, ...]
    anomaly: AnomalyConfig | None = None

    @model_validator(mode="after")
    def _unique(self) -> _CuratedFile:
        _require_unique((i.id for i in self.items), "items", "curated item")
        return self


class DestinationConfig(_Model):
    """A Destination: who owns the audience, which Publisher, and the address it understands."""

    id: Identifier
    kind: Literal["personal", "third_party"]
    publisher: Identifier
    target: Text
    attribution_tag: Annotated[str, StringConstraints(pattern=r"^[a-z0-9]{1,50}$")] | None = None

    def to_destination(self) -> Destination:
        return Destination(
            id=self.id,
            kind=DestinationKind(self.kind),
            publisher=self.publisher,
            target=self.target,
            attribution_tag=self.attribution_tag,
        )


class RoutingRuleConfig(_Model):
    """A Routing Rule: (Market, Niche or ``*``, classification) to one or more Destinations."""

    market: MarketField
    niche: NicheReference
    classification: Literal[
        "promotion", "possible_price_bug", "resale_opportunity", "coupon", "perk"
    ]
    destinations: tuple[Identifier, ...] = Field(min_length=1)
    great_deals_only: StrictBool = False
    marked_only: StrictBool = False


class TargetPriceConfig(_Model):
    """A product and the price at or below which it is a Great Deal (ADR 0030)."""

    id: Identifier
    name: Text
    market: MarketField
    product_keys: tuple[ProductKeyField, ...] = Field(min_length=1)
    max_price: PositiveDecimal

    def to_target(self) -> TargetPrice:
        return TargetPrice(
            id=self.id,
            name=self.name,
            market=self.market,
            product_keys=frozenset(self.product_keys),
            max_price=Money(self.max_price, self.market.currency),
        )


class PriceDropConfig(_Model):
    """``[great_deals.price_drop]``: a price this far below the Product's own history (ADR 0069)."""

    min_drop_percent: Annotated[ExactDecimal, Field(gt=0, lt=100)]
    min_samples: Annotated[StrictInt, Field(ge=1)]
    lookback_days: Annotated[StrictInt, Field(ge=1, le=3650)] = 90

    def to_rules(self) -> PriceDropRules:
        return PriceDropRules(
            min_drop_percent=self.min_drop_percent,
            min_samples=self.min_samples,
            lookback_days=self.lookback_days,
        )


class GreatDealsConfig(_Model):
    """The Great Deal policy: targets, and optionally the price drop and the community signal
    (ADR 0030, ADR 0069).

    The three community keys go together; leaving all three out turns the community signal off.
    ``[great_deals.price_drop]`` needs the price history (a SQLite state file).
    """

    purchase_words: tuple[Text, ...] | None = Field(default=None, min_length=1)
    min_purchase_comments: Annotated[StrictInt, Field(ge=1)] | None = None
    window_minutes: Annotated[StrictInt, Field(ge=1, le=1440)] | None = None
    targets: tuple[TargetPriceConfig, ...] = ()
    price_drop: PriceDropConfig | None = None

    @model_validator(mode="after")
    def _consistent(self) -> GreatDealsConfig:
        _require_unique((t.id for t in self.targets), "targets", "target")
        given = [
            self.purchase_words is not None,
            self.min_purchase_comments is not None,
            self.window_minutes is not None,
        ]
        if any(given) and not all(given):
            raise ValueError(
                "purchase_words, min_purchase_comments, and window_minutes go together"
            )
        self.community_rules()  # domain validation, so a bad word fails at load time
        return self

    def community_rules(self) -> CommunitySignalRules | None:
        if (
            self.purchase_words is None
            or self.min_purchase_comments is None
            or self.window_minutes is None
        ):
            return None
        return CommunitySignalRules(
            purchase_words=self.purchase_words,
            min_purchase_comments=self.min_purchase_comments,
            window_minutes=self.window_minutes,
        )


class _RoutingFile(_Model):
    single_channel_stores: tuple[Identifier, ...] = ()
    destinations: tuple[DestinationConfig, ...] = Field(min_length=1)
    rules: tuple[RoutingRuleConfig, ...] = Field(min_length=1)
    great_deals: GreatDealsConfig | None = None

    @model_validator(mode="after")
    def _references(self) -> _RoutingFile:
        if len(set(self.single_channel_stores)) != len(self.single_channel_stores):
            raise ValueError("single_channel_stores: a store is listed twice")
        _require_unique((d.id for d in self.destinations), "destinations", "destination")
        tags: set[str] = set()
        for index, item in enumerate(self.destinations):
            if item.attribution_tag in tags:
                raise ValueError(
                    f"destinations[{index}].attribution_tag: {item.attribution_tag!r} already"
                    " names another destination"
                )
            if item.attribution_tag is not None:
                tags.add(item.attribution_tag)
        known = {d.id for d in self.destinations}
        for number, rule in enumerate(self.rules):
            for destination in rule.destinations:
                if destination not in known:
                    raise ValueError(
                        f"rules[{number}].destinations: unknown destination {destination!r}"
                    )
            if len(set(rule.destinations)) != len(rule.destinations):
                raise ValueError(
                    f"rules[{number}].destinations: a destination is listed twice"
                    " (the offer would be published twice)"
                )
        return self


class SourcePolicyConfig(_Model):
    """A Source: the plugin that reads it (ADR 0037) and its republication policy.

    Republication is opt-in, except for monitored Telegram channels, which are eligible unless
    ``third_party_republication = false`` turns one off (ADR 0044).
    """

    id: Identifier
    plugin: Identifier | None = None
    third_party_republication: StrictBool = False

    @model_validator(mode="before")
    @classmethod
    def _telegram_is_eligible_by_default(cls, data: Any) -> Any:
        if (
            isinstance(data, dict)
            and data.get("plugin") == "telegram"
            and "third_party_republication" not in data
        ):
            return {**data, "third_party_republication": True}
        return data


class _SourcesFile(_Model):
    sources: tuple[SourcePolicyConfig, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique(self) -> _SourcesFile:
        _require_unique((s.id for s in self.sources), "sources", "source")
        return self


class PriceBugHistoryConfig(_Model):
    """Which earlier prices make the usual price of a Product (``[price_bug.history]``)."""

    min_samples: Annotated[StrictInt, Field(ge=1)]
    lookback_days: Annotated[StrictInt, Field(ge=1, le=3650)]
    max_spread: Annotated[ExactDecimal, Field(ge=1)]


class PriceBugConfig(_Model):
    """Possible Price Bug triggers: extreme discount, text signals, and two optional price marks.

    A ceiling in ``store_max_price`` is in the Offer's currency, belongs to the retailer of the link
    and applies only to the ``expensive_product_types`` (ADR 0117). ``history`` marks a price at
    least ``extreme_discount_percent`` below the usual one of the same Product (ADR 0118).
    """

    extreme_discount_percent: Annotated[ExactDecimal, Field(gt=0, lt=100)]
    signals: tuple[Text, ...] = Field(min_length=1)
    store_max_price: dict[Identifier, PositiveDecimal] = Field(default_factory=dict)
    expensive_product_types: tuple[Text, ...] = ()
    history: PriceBugHistoryConfig | None = None

    @model_validator(mode="after")
    def _is_valid_for_the_domain(self) -> PriceBugConfig:
        self.to_rules()
        return self

    def to_rules(self) -> PriceBugRules:
        h = self.history
        return PriceBugRules(
            self.extreme_discount_percent,
            self.signals,
            store_max_price=tuple(self.store_max_price.items()),
            expensive_product_types=self.expensive_product_types,
            history=None if h is None else PriceHistoryRules(**h.model_dump()),
        )


class _ClassificationFile(_Model):
    price_bug: PriceBugConfig
    perks: dict[PerkKind, tuple[Text, ...]] = Field(default_factory=dict)


class WatchRuleConfig(_Model):
    """A keyword Watch Rule in optional ``watches.toml`` (ADR 0068)."""

    id: Identifier
    name: Text
    market: MarketField
    required_words: tuple[Text, ...] = Field(min_length=1)
    excluded_words: tuple[Text, ...] = ()
    destinations: tuple[Identifier, ...] = Field(min_length=1)
    max_price: PositiveDecimal | None = None
    niches: tuple[Identifier, ...] = ()
    retailers: tuple[Identifier, ...] = ()

    @model_validator(mode="after")
    def _is_valid_for_the_domain(self) -> WatchRuleConfig:
        if len(set(self.niches)) != len(self.niches):
            raise ValueError("niches: a niche is listed twice")
        if len(set(self.retailers)) != len(self.retailers):
            raise ValueError("retailers: a retailer is listed twice")
        self.to_rule()
        return self

    def to_rule(self) -> WatchRule:
        return WatchRule(
            id=self.id,
            name=self.name,
            market=self.market,
            required_words=self.required_words,
            excluded_words=self.excluded_words,
            destinations=self.destinations,
            max_price=(
                None if self.max_price is None else Money(self.max_price, self.market.currency)
            ),
            niches=frozenset(self.niches),
            retailers=frozenset(self.retailers),
        )


class _WatchesFile(_Model):
    watches: tuple[WatchRuleConfig, ...] = ()

    @model_validator(mode="after")
    def _unique(self) -> _WatchesFile:
        _require_unique((w.id for w in self.watches), "watches", "watch")
        return self


class UirasuConfig(_Model):
    """The validated configuration of one directory (ADR 0025)."""

    niches: tuple[NicheConfig, ...]
    sellers: SellersConfig
    curated_items: tuple[CuratedItemConfig, ...]
    anomaly: AnomalyConfig | None = None
    destinations: tuple[DestinationConfig, ...]
    routing_rules: tuple[RoutingRuleConfig, ...]
    sources: tuple[SourcePolicyConfig, ...]
    price_bug: PriceBugConfig
    perks: dict[PerkKind, tuple[Text, ...]] = Field(default_factory=dict)
    great_deals: GreatDealsConfig | None = None
    single_channel_stores: tuple[Identifier, ...] = ()
    watches: tuple[WatchRuleConfig, ...] = ()

    def price_bug_rules(self) -> PriceBugRules:
        """The domain rules for Promotion vs. Possible Price Bug (#22)."""
        return self.price_bug.to_rules()

    def great_deal_policy(self) -> GreatDealPolicy:
        """The domain Great Deal policy from ``routing.toml`` (ADR 0030).

        Without a ``[great_deals]`` section only Possible Price Bugs are Great Deals.
        """
        if self.great_deals is None:
            return GreatDealPolicy(targets=(), community=None)
        section = self.great_deals
        return GreatDealPolicy(
            targets=tuple(t.to_target() for t in section.targets),
            community=section.community_rules(),
            price_drop=None if section.price_drop is None else section.price_drop.to_rules(),
        )

    def router(self) -> Router:
        """The domain Router built from ``routing.toml`` and ``sources.toml`` (#24)."""
        return Router(
            destinations=tuple(d.to_destination() for d in self.destinations),
            rules=tuple(
                RoutingRule(
                    market=r.market,
                    niche=r.niche,
                    kind=AlertKind(r.classification),
                    destinations=r.destinations,
                    great_deals_only=r.great_deals_only,
                    marked_only=r.marked_only,
                )
                for r in self.routing_rules
            ),
            third_party_sources=frozenset(
                s.id for s in self.sources if s.third_party_republication
            ),
            single_channel_stores=frozenset(self.single_channel_stores),
        )

    def curated_items_for_radar(self) -> tuple[CuratedItem, ...]:
        """The domain Curated Items for the resale radar (#23)."""
        return tuple(item.to_item() for item in self.curated_items)

    def watch_rules(self) -> tuple[WatchRule, ...]:
        """The domain keyword Watch Rules from optional ``watches.toml`` (ADR 0068)."""
        return tuple(watch.to_rule() for watch in self.watches)

    def niche_classifier(self) -> RuleNicheClassifier:
        """The Stage 1 rule classifier built from ``niches.toml`` (#20)."""
        return RuleNicheClassifier([n.to_niche() for n in self.niches])

    def republishes_to_third_party(self, source_id: str) -> bool:
        """Whether a Source is eligible for ``third_party`` publication (unknown ones never are)."""
        return any(s.id == source_id and s.third_party_republication for s in self.sources)


def _location(loc: tuple[int | str, ...]) -> str:
    text = ""
    for part in loc:
        text += f"[{part}]" if isinstance(part, int) else (f".{part}" if text else str(part))
    return text or "(file)"


def _describe(error: ValidationError, file_name: str) -> str:
    errors = error.errors(include_url=False)
    # When an item of a list is invalid, Pydantic also reports the list as too short (it counts
    # only the valid items). That echo hides the real cause, so it is dropped.
    item_locs = [e["loc"] for e in errors]
    real = [
        e
        for e in errors
        if not (
            e["type"] == "too_short"
            and any(
                loc[: len(e["loc"])] == e["loc"] and len(loc) > len(e["loc"]) for loc in item_locs
            )
        )
    ]
    problems = []
    for e in real:
        # Our own checks raise ValueError; Pydantic prefixes those with "Value error, ".
        message = e["msg"].removeprefix("Value error, ")
        problems.append(f"{_location(e['loc'])}: {message}" if e["loc"] else message)
    return f"{file_name}: " + "; ".join(problems)


def _read(directory: Path, file_name: str) -> dict[str, Any]:
    """Read one configuration file, which must be a regular file directly inside ``directory``.

    The folder comes from the command line (``--config``); a file that is a link pointing anywhere
    else (another folder, a subfolder, a system file) is refused, so the loader never reads, or
    echoes in an error, a file outside the folder the operator chose (#158). Hard links and a file
    swapped for a link between this check and the read stay out of scope: both need write access
    to the folder itself.
    """
    folder = directory.resolve()
    path = (folder / file_name).resolve()
    if path.parent != folder:
        raise ConfigError(f"{file_name}: points outside the configuration folder {folder}")
    if not path.exists():
        raise ConfigError(f"{file_name}: file not found in {directory}")
    if not path.is_file():
        raise ConfigError(f"{file_name}: not a regular file in {directory}")
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{file_name}: invalid TOML: {exc}") from None
    except UnicodeDecodeError as exc:
        raise ConfigError(
            f"{file_name}: not UTF-8 text (save the file as UTF-8): {exc.reason} "
            f"at byte {exc.start}"
        ) from None


_ModelT = TypeVar("_ModelT", bound=BaseModel)


def _validate(model: type[_ModelT], data: dict[str, Any], file_name: str) -> _ModelT:
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(_describe(exc, file_name)) from None


def _read_optional(directory: Path, file_name: str) -> dict[str, Any] | None:
    """Read an optional TOML file inside ``directory``; symlinks still go through ``_read``."""
    entry = directory.resolve() / file_name
    if not entry.is_symlink() and not entry.exists():
        return None
    return _read(directory, file_name)


def _check_marked_only(
    number: int, rule: RoutingRuleConfig, destinations: tuple[DestinationConfig, ...]
) -> None:
    """A ``marked_only`` rule that could never deliver anything is a mistake (ADR 0114)."""
    if not rule.marked_only:
        return
    where = f"routing.toml: rules[{number}].marked_only"
    if rule.classification == "coupon":
        raise ConfigError(f"{where}: a coupon is never marked, so the rule never applies")
    public = sorted(
        d.id for d in destinations if d.id in rule.destinations and d.kind != "personal"
    )
    if public:
        raise ConfigError(
            f"{where}: a marked Offer never reaches {', '.join(public)} (not personal)"
        )


def _check_watch_references(
    watches: tuple[WatchRuleConfig, ...], destination_ids: set[str], niche_ids: set[str]
) -> None:
    for number, watch in enumerate(watches):
        for destination in watch.destinations:
            if destination not in destination_ids:
                raise ConfigError(
                    f"watches.toml: watches[{number}].destinations: unknown destination "
                    f"{destination!r} (not in routing.toml)"
                )
        for niche in watch.niches:
            if niche not in niche_ids:
                raise ConfigError(
                    f"watches.toml: watches[{number}].niches: unknown niche {niche!r} "
                    "(not in niches.toml)"
                )


def load_config(directory: str | Path) -> UirasuConfig:
    """Load and validate the configuration files of ``directory`` (``CONFIG_FILES``).

    Raises:
        ConfigError: naming the file and the key of the first file with problems, or a rule
            that names a niche or destination missing from its defining file.
    """
    folder = Path(directory)
    niches = _validate(_NichesFile, _read(folder, "niches.toml"), "niches.toml")
    sellers = _validate(SellersConfig, _read(folder, "sellers.toml"), "sellers.toml")
    curated = _validate(_CuratedFile, _read(folder, "curated.toml"), "curated.toml")
    routing = _validate(_RoutingFile, _read(folder, "routing.toml"), "routing.toml")
    sources = _validate(_SourcesFile, _read(folder, "sources.toml"), "sources.toml")
    classification = _validate(
        _ClassificationFile, _read(folder, "classification.toml"), "classification.toml"
    )
    watches_data = _read_optional(folder, "watches.toml")
    watches_file = (
        _WatchesFile()
        if watches_data is None
        else _validate(_WatchesFile, watches_data, "watches.toml")
    )
    niche_ids = {n.id for n in niches.niches}
    destination_ids = {d.id for d in routing.destinations}
    if (mixed := mixed_audience(d.to_destination() for d in routing.destinations)) is not None:
        one, other = mixed
        raise ConfigError(
            f"routing.toml: destinations: {one.id!r} and {other.id!r} have the same address, one"
            " personal and one public, so what is only for the owner would be public"
        )
    for number, rule in enumerate(routing.rules):
        if rule.niche != ANY_NICHE and rule.niche not in niche_ids:
            raise ConfigError(
                f"routing.toml: rules[{number}].niche: unknown niche {rule.niche!r}"
                " (not in niches.toml)"
            )
        _check_marked_only(number, rule, routing.destinations)
    _check_watch_references(watches_file.watches, destination_ids, niche_ids)
    return UirasuConfig(
        niches=niches.niches,
        sellers=sellers,
        curated_items=curated.items,
        anomaly=curated.anomaly,
        destinations=routing.destinations,
        routing_rules=routing.rules,
        sources=sources.sources,
        price_bug=classification.price_bug,
        perks=classification.perks,
        great_deals=routing.great_deals,
        single_channel_stores=routing.single_channel_stores,
        watches=watches_file.watches,
    )
