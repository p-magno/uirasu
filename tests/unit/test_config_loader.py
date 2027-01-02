"""Unit tests for the TOML configuration loader (issue #19, ADR 0025)."""

from __future__ import annotations

import shutil
from decimal import Decimal
from pathlib import Path

import pytest

from uirasu.config import CONFIG_FILES, OPTIONAL_CONFIG_FILES, ConfigError, load_config
from uirasu.config.awin import AWIN_FILE
from uirasu.config.enrichment import ENRICHMENT_FILE
from uirasu.config.feeds import FEEDS_FILE
from uirasu.config.loader import SellersConfig
from uirasu.config.scoring import SCORING_FILE
from uirasu.domain.money import MARKET_BR
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.domain.routing import AlertKind

EXAMPLES = Path(__file__).resolve().parents[2] / "config" / "examples"


@pytest.fixture
def config_dir(tmp_path: Path) -> Path:
    """A writable copy of the shipped examples."""
    target = tmp_path / "config"
    shutil.copytree(EXAMPLES, target)
    return target


def _write(folder: Path, file_name: str, text: str) -> None:
    (folder / file_name).write_text(text, encoding="utf-8")


def _error(folder: Path) -> str:
    with pytest.raises(ConfigError) as caught:
        load_config(folder)
    return str(caught.value)


@pytest.mark.unit
class TestShippedExamples:
    """The examples in config/examples load and hold only synthetic data."""

    def test_examples_load(self) -> None:
        config = load_config(EXAMPLES)
        ids = [n.id for n in config.niches]
        assert {"hardware", "peripherals", "fashion", "supplements", "store_campaigns"} <= set(ids)
        assert len(ids) == len(set(ids)) == 27
        assert config.curated_items[0].market == MARKET_BR
        assert config.curated_items[0].expected_resale_price == Decimal("450.00")
        assert config.curated_items[0].product_keys == (
            ProductKey(ProductKeyKind.NATIVE, "amazon:B0EXAMPLE1"),
            ProductKey(ProductKeyKind.TITLE, "1tb kingston nv2 ssd"),
        )
        assert {d.kind for d in config.destinations} == {"personal", "third_party"}
        assert config.routing_rules[0].classification == "resale_opportunity"

    def test_every_subject_has_its_own_file(self) -> None:
        # feeds.toml and awin.toml belong to their Source plugins (ADR 0040).
        expected = sorted(
            (
                *CONFIG_FILES,
                *OPTIONAL_CONFIG_FILES,
                AWIN_FILE,
                FEEDS_FILE,
                SCORING_FILE,
                ENRICHMENT_FILE,
            )
        )
        assert sorted(p.name for p in EXAMPLES.glob("*.toml")) == expected

    def test_examples_hold_no_real_handles_or_secrets(self) -> None:
        text = "\n".join(p.read_text(encoding="utf-8") for p in EXAMPLES.glob("*.toml")).lower()
        for forbidden in ("@", "t.me/", "token", "api_key", "password", "/users/", "c:\\"):
            assert forbidden not in text

    def test_accepts_a_string_path(self) -> None:
        assert load_config(str(EXAMPLES)).sources[0].id == "example"


@pytest.mark.unit
class TestSellerFloors:
    """Per-retailer floors fall back to the defaults key by key."""

    def test_retailer_values_override_defaults(self) -> None:
        sellers = load_config(EXAMPLES).sellers
        amazon = sellers.floors_for("amazon")
        assert (amazon.min_rating, amazon.min_sales) == (Decimal("4.7"), 500)
        kabum = sellers.floors_for("kabum")
        assert (kabum.min_rating, kabum.min_sales) == (Decimal("4.5"), 100)
        mercado_livre = sellers.floors_for("mercado_livre")  # overrides only min_sales
        assert (mercado_livre.min_rating, mercado_livre.min_sales) == (Decimal("4.5"), 1000)

    def test_unknown_retailer_uses_defaults(self) -> None:
        sellers = load_config(EXAMPLES).sellers
        assert sellers.floors_for("unknown-store") == sellers.defaults
        assert sellers.floors_for(None) == sellers.defaults
        assert sellers.first_party_sellers("unknown-store") == ()
        assert sellers.first_party_sellers("amazon") == ("Amazon.com.br",)

    def test_official_store_flag_can_be_overridden(self) -> None:
        sellers = SellersConfig.model_validate(
            {
                "defaults": {"official_store_is_verified": True},
                "retailers": [{"id": "shopee", "official_store_is_verified": False}],
            }
        )
        assert sellers.floors_for("shopee").official_store_is_verified is False


@pytest.mark.unit
class TestRepublicationPolicy:
    """Per-Source eligibility: opt-in (ADR 0006), except monitored Telegram (ADR 0044)."""

    def test_opt_in_default_false_and_unknown_sources(self) -> None:
        config = load_config(EXAMPLES)
        assert config.republishes_to_third_party("example") is True
        assert config.republishes_to_third_party("curated-channel") is False
        assert config.republishes_to_third_party("never-declared") is False

    def test_only_the_telegram_plugin_is_eligible_without_the_key(self, config_dir: Path) -> None:
        _write(
            config_dir,
            "sources.toml",
            """
            [[sources]]
            id = "monitored"
            plugin = "telegram"
            [[sources]]
            id = "switched-on"
            plugin = "telegram"
            third_party_republication = true
            [[sources]]
            id = "switched-off"
            plugin = "telegram"
            third_party_republication = false
            [[sources]]
            id = "telegram"
            [[sources]]
            id = "feed"
            plugin = "rss"
            [[sources]]
            id = "lookalike"
            plugin = "telegram-copy"
            [[sources]]
            id = "opted-in"
            plugin = "example"
            third_party_republication = true
            """,
        )
        config = load_config(config_dir)
        eligible = {"monitored", "switched-on", "opted-in"}
        assert config.router().third_party_sources == eligible
        assert {s.id for s in config.sources if config.republishes_to_third_party(s.id)} == eligible

    @pytest.mark.parametrize("value", ['"false"', '"yes"', "0", "1"])
    def test_an_invalid_telegram_switch_is_an_error_not_the_default(
        self, config_dir: Path, value: str
    ) -> None:
        _write(
            config_dir,
            "sources.toml",
            f'[[sources]]\nid = "a"\nplugin = "telegram"\nthird_party_republication = {value}',
        )
        assert "sources.toml: sources[0].third_party_republication" in _error(config_dir)


@pytest.mark.unit
class TestFailFast:
    """Every problem stops loading with the file and the key in the message."""

    @pytest.mark.parametrize("file_name", CONFIG_FILES)
    def test_missing_file(self, config_dir: Path, file_name: str) -> None:
        (config_dir / file_name).unlink()
        assert _error(config_dir).startswith(f"{file_name}: file not found")

    def test_missing_directory(self, tmp_path: Path) -> None:
        assert "niches.toml: file not found" in _error(tmp_path / "nowhere")

    def test_file_that_points_outside_the_folder_is_refused(
        self, config_dir: Path, tmp_path: Path
    ) -> None:
        outside = tmp_path / "outside.toml"
        outside.write_text((config_dir / "niches.toml").read_text(encoding="utf-8"), "utf-8")
        (config_dir / "niches.toml").unlink()
        (config_dir / "niches.toml").symlink_to(outside)
        assert _error(config_dir).startswith("niches.toml: points outside the configuration folder")

    def test_folder_in_place_of_a_file_is_refused(self, config_dir: Path) -> None:
        (config_dir / "sellers.toml").unlink()
        (config_dir / "sellers.toml").mkdir()
        assert _error(config_dir).startswith("sellers.toml: not a regular file")

    def test_relative_folder_still_loads(
        self, config_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(config_dir.parent)
        assert load_config(Path(config_dir.name)).niches

    def test_link_that_stays_inside_the_folder_still_loads(self, config_dir: Path) -> None:
        (config_dir / "niches.toml").rename(config_dir / "niches.real.toml")
        (config_dir / "niches.toml").symlink_to(config_dir / "niches.real.toml")
        assert load_config(config_dir).niches

    def test_malformed_toml_names_the_file_and_line(self, config_dir: Path) -> None:
        _write(config_dir, "niches.toml", '[[niches]]\nid = "hardware\n')
        message = _error(config_dir)
        assert message.startswith("niches.toml: invalid TOML:")
        assert "line 2" in message

    def test_missing_required_key(self, config_dir: Path) -> None:
        _write(config_dir, "niches.toml", '[[niches]]\nid = "hardware"\nkeywords = ["ssd"]\n')
        assert _error(config_dir) == "niches.toml: niches[0].name: Field required"

    def test_unknown_key_is_refused(self, config_dir: Path) -> None:
        _write(
            config_dir,
            "niches.toml",
            '[[niches]]\nid = "hardware"\nname = "HW"\nkeyword = ["ssd"]\nbrands = ["amd"]\n',
        )
        assert "niches[0].keyword: Extra inputs are not permitted" in _error(config_dir)

    def test_an_empty_list_is_still_reported_as_too_short(self, config_dir: Path) -> None:
        _write(config_dir, "sources.toml", "sources = []\n")
        assert "sources.toml: sources: Tuple should have at least 1 item" in _error(config_dir)

    def test_niche_needs_keywords_or_brands(self, config_dir: Path) -> None:
        _write(config_dir, "niches.toml", '[[niches]]\nid = "hardware"\nname = "HW"\n')
        assert "needs at least one keyword or brand" in _error(config_dir)

    def test_duplicate_ids(self, config_dir: Path) -> None:
        niche = '[[niches]]\nid = "hardware"\nname = "HW"\nkeywords = ["ssd"]\n'
        _write(config_dir, "niches.toml", niche + niche)
        assert _error(config_dir) == "niches.toml: niches[1].id: duplicate niche id 'hardware'"

    @pytest.mark.parametrize(
        ("value", "fragment"),
        [
            ("450.0", "write amounts and percentages as strings"),
            ('"abc"', "not a decimal number"),
            ('"NaN"', "not a finite decimal number"),
            ('"-1"', "greater than 0"),
            ("true", "write amounts and percentages as strings"),
            ("[1]", "expected a decimal string"),
        ],
    )
    def test_amounts_must_be_exact_positive_decimals(
        self, config_dir: Path, value: str, fragment: str
    ) -> None:
        text = (config_dir / "curated.toml").read_text(encoding="utf-8")
        text = text.replace('expected_resale_price = "450.00"', f"expected_resale_price = {value}")
        _write(config_dir, "curated.toml", text)
        message = _error(config_dir)
        assert message.startswith("curated.toml: items[0].expected_resale_price:")
        assert fragment in message

    def test_integer_amounts_are_exact(self, config_dir: Path) -> None:
        text = (config_dir / "curated.toml").read_text(encoding="utf-8")
        _write(config_dir, "curated.toml", text.replace('"25.00"', "25"))
        assert load_config(config_dir).curated_items[0].shipping_cost == Decimal(25)

    def test_fee_percent_is_bounded(self, config_dir: Path) -> None:
        text = (config_dir / "curated.toml").read_text(encoding="utf-8")
        _write(config_dir, "curated.toml", text.replace('"12"', '"120"', 1))
        assert "items[0].marketplace_fee_percent" in _error(config_dir)

    def test_curated_item_needs_a_margin_floor(self, config_dir: Path) -> None:
        text = (config_dir / "curated.toml").read_text(encoding="utf-8")
        text = text.replace('min_net_margin = "40.00"\n', "").replace(
            'min_net_margin_percent = "10"\n', ""
        )
        _write(config_dir, "curated.toml", text)
        assert "needs min_net_margin and/or min_net_margin_percent" in _error(config_dir)

    @pytest.mark.parametrize(
        ("key", "fragment"),
        [
            ('"B0EXAMPLE1"', "expected 'native:<retailer>:<id>' or 'title:<signature>'"),
            ('"gtin:7891234567890"', "invalid product key"),
            ('"title:SSD Kingston"', "invalid product key"),
            ('"native:B0EXAMPLE1"', "invalid product key"),
        ],
    )
    def test_product_keys_are_validated(self, config_dir: Path, key: str, fragment: str) -> None:
        text = (config_dir / "curated.toml").read_text(encoding="utf-8")
        _write(config_dir, "curated.toml", text.replace('"native:amazon:B0EXAMPLE1"', key))
        message = _error(config_dir)
        assert "items[0].product_keys[0]" in message
        assert fragment in message

    @pytest.mark.parametrize(("market", "fragment"), [('"XX"', "Unknown market"), ("7", "market")])
    def test_market_must_be_known(self, config_dir: Path, market: str, fragment: str) -> None:
        text = (config_dir / "curated.toml").read_text(encoding="utf-8")
        _write(config_dir, "curated.toml", text.replace('market = "BR"', f"market = {market}", 1))
        message = _error(config_dir)
        assert "items[0].market" in message
        assert fragment in message

    def test_rating_scale_is_zero_to_five(self, config_dir: Path) -> None:
        text = (config_dir / "sellers.toml").read_text(encoding="utf-8")
        _write(config_dir, "sellers.toml", text.replace('min_rating = "4.7"', 'min_rating = "47"'))
        assert "sellers.toml: retailers[0].min_rating" in _error(config_dir)

    def test_sales_floor_is_a_whole_number(self, config_dir: Path) -> None:
        text = (config_dir / "sellers.toml").read_text(encoding="utf-8")
        _write(config_dir, "sellers.toml", text.replace("min_sales = 500", 'min_sales = "500"'))
        assert "sellers.toml: retailers[0].min_sales" in _error(config_dir)

    def test_sellers_defaults_are_required(self, config_dir: Path) -> None:
        _write(config_dir, "sellers.toml", '[[retailers]]\nid = "amazon"\n')
        assert _error(config_dir) == "sellers.toml: defaults: Field required"

    def test_destination_kind_is_personal_or_third_party(self, config_dir: Path) -> None:
        text = (config_dir / "routing.toml").read_text(encoding="utf-8")
        _write(config_dir, "routing.toml", text.replace('kind = "personal"', 'kind = "public"'))
        assert "routing.toml: destinations[0].kind" in _error(config_dir)

    def test_rule_names_a_declared_destination(self, config_dir: Path) -> None:
        text = (config_dir / "routing.toml").read_text(encoding="utf-8")
        _write(config_dir, "routing.toml", text.replace('["public-hardware"]', '["nowhere"]'))
        assert _error(config_dir) == (
            "routing.toml: rules[1].destinations: unknown destination 'nowhere'"
        )

    def test_rule_does_not_list_a_destination_twice(self, config_dir: Path) -> None:
        text = (config_dir / "routing.toml").read_text(encoding="utf-8")
        _write(
            config_dir,
            "routing.toml",
            text.replace('["public-hardware"]', '["public-hardware", "public-hardware"]'),
        )
        assert "rules[1].destinations: a destination is listed twice" in _error(config_dir)

    def test_single_channel_stores_reach_the_router(self) -> None:
        config = load_config(EXAMPLES)
        assert config.single_channel_stores == ("shopee",)
        assert config.router().is_single_channel("shopee")

    @pytest.mark.parametrize(
        ("value", "message"),
        [
            ('["Shopee"]', "routing.toml: single_channel_stores"),
            (
                '["shopee", "shopee"]',
                "routing.toml: single_channel_stores: a store is listed twice",
            ),
        ],
    )
    def test_single_channel_stores_are_checked(
        self, config_dir: Path, value: str, message: str
    ) -> None:
        text = (config_dir / "routing.toml").read_text(encoding="utf-8")
        _write(
            config_dir,
            "routing.toml",
            text.replace('single_channel_stores = ["shopee"]', f"single_channel_stores = {value}"),
        )
        assert message in _error(config_dir)

    def test_great_deals_only_must_be_a_real_boolean(self, config_dir: Path) -> None:
        text = (config_dir / "routing.toml").read_text(encoding="utf-8")
        _write(
            config_dir,
            "routing.toml",
            text.replace("great_deals_only = true", 'great_deals_only = "yes"'),
        )
        assert "routing.toml: rules[3].great_deals_only" in _error(config_dir)

    @pytest.mark.parametrize(
        "target",
        ["example-general-channel", "@Example-General-Channel", " example-general-channel"],
    )
    def test_a_personal_destination_on_a_public_channel_is_refused_without_any_marked_rule(
        self, config_dir: Path, target: str
    ) -> None:
        text = (config_dir / "routing.toml").read_text(encoding="utf-8")
        _write(config_dir, "routing.toml", text.replace('"resale-radar"', f'"{target}"'))
        error = _error(config_dir)
        assert "routing.toml: destinations" in error
        assert "personal-resale" in error
        assert "public-general" in error

    def test_a_marked_only_rule_reaches_the_router(self, config_dir: Path) -> None:
        self._add_marked_rule(config_dir, "personal-resale")
        rules = load_config(config_dir).router().rules
        assert [r.marked_only for r in rules] == [False] * (len(rules) - 1) + [True]

    @pytest.mark.parametrize(
        ("destination", "kind", "message"),
        [
            ("public-general", "promotion", "public-general"),
            ("personal-resale", "coupon", "coupon"),
        ],
    )
    def test_a_marked_only_rule_that_can_never_apply_is_refused(
        self, config_dir: Path, destination: str, kind: str, message: str
    ) -> None:
        self._add_marked_rule(config_dir, destination, kind)
        error = _error(config_dir)
        assert "routing.toml: rules[" in error
        assert "marked_only" in error
        assert message in error

    @staticmethod
    def _add_marked_rule(config_dir: Path, destination: str, kind: str = "promotion") -> None:
        text = (config_dir / "routing.toml").read_text(encoding="utf-8")
        rule = (
            f'\n[[rules]]\nmarket = "BR"\nniche = "*"\nclassification = "{kind}"\n'
            f'destinations = ["{destination}"]\nmarked_only = true\n'
        )
        _write(config_dir, "routing.toml", text + rule)

    def test_invalid_niche_reference_points_at_the_key(self, config_dir: Path) -> None:
        text = (config_dir / "routing.toml").read_text(encoding="utf-8")
        _write(
            config_dir, "routing.toml", text.replace('niche = "hardware"', 'niche = "Bad Niche"')
        )
        message = _error(config_dir)
        assert message.startswith("routing.toml: rules[1].niche: String should match pattern")
        assert "constrained" not in message
        assert "literal" not in message

    def test_non_utf8_file_names_the_file(self, config_dir: Path) -> None:
        (config_dir / "niches.toml").write_bytes(
            b'[[niches]]\nid = "hw"\nname = "V\xeddeo"\nkeywords = ["ssd"]\n'
        )
        assert _error(config_dir).startswith("niches.toml: not UTF-8 text")

    def test_rule_names_a_declared_niche(self, config_dir: Path) -> None:
        text = (config_dir / "routing.toml").read_text(encoding="utf-8")
        _write(config_dir, "routing.toml", text.replace('niche = "hardware"', 'niche = "garden"'))
        assert _error(config_dir) == (
            "routing.toml: rules[1].niche: unknown niche 'garden' (not in niches.toml)"
        )

    def test_a_coupon_rule_routes_coupons(self, config_dir: Path) -> None:
        text = (config_dir / "routing.toml").read_text(encoding="utf-8")
        rule = '[[rules]]\nmarket = "BR"\nniche = "*"\nclassification = "coupon"\n'
        rule += 'destinations = ["public-general"]\n\n'
        _write(config_dir, "routing.toml", text.replace("[[rules]]", rule + "[[rules]]", 1))
        router = load_config(config_dir).router()
        routed = router.route(
            market=MARKET_BR, niche="hardware", kind=AlertKind.COUPON, source="example"
        )
        assert [d.id for d in routed] == ["public-general"]

    def test_classification_is_one_of_the_four(self, config_dir: Path) -> None:
        text = (config_dir / "routing.toml").read_text(encoding="utf-8")
        _write(config_dir, "routing.toml", text.replace('"promotion"', '"deal"'))
        assert "routing.toml: rules[1].classification" in _error(config_dir)

    def test_republication_flag_must_be_a_boolean(self, config_dir: Path) -> None:
        text = (config_dir / "sources.toml").read_text(encoding="utf-8")
        _write(config_dir, "sources.toml", text.replace("= true", '= "yes"'))
        assert "sources.toml: sources[0].third_party_republication" in _error(config_dir)

    def test_ids_are_lowercase_slugs(self, config_dir: Path) -> None:
        text = (config_dir / "sources.toml").read_text(encoding="utf-8")
        _write(config_dir, "sources.toml", text.replace('id = "example"', 'id = "Example Src"'))
        assert "sources.toml: sources[0].id" in _error(config_dir)

    def test_empty_file_reports_the_missing_top_level_key(self, config_dir: Path) -> None:
        _write(config_dir, "sources.toml", "")
        assert _error(config_dir) == "sources.toml: sources: Field required"


@pytest.mark.unit
def test_curated_item_accepts_domain_objects_built_in_code() -> None:
    """Programmatic configuration (tests, the demo) may pass Market and ProductKey directly."""
    from uirasu.config.loader import CuratedItemConfig

    key = ProductKey(ProductKeyKind.NATIVE, "kabum:123456")
    item = CuratedItemConfig.model_validate(
        {
            "id": "ssd",
            "name": "SSD",
            "market": MARKET_BR,
            "product_keys": [key],
            "expected_resale_price": "100",
            "min_net_margin": "10",
        }
    )
    assert (item.market, item.product_keys) == (MARKET_BR, (key,))


@pytest.mark.unit
class TestGreatDealsSection:
    """routing.toml [great_deals] (ADR 0030, #106)."""

    def test_sample_policy(self) -> None:
        policy = load_config(EXAMPLES).great_deal_policy()
        assert [t.id for t in policy.targets] == ["console-example"]
        assert policy.targets[0].max_price.currency == "BRL"
        assert policy.community is not None
        assert (policy.community.min_purchase_comments, policy.community.window_minutes) == (2, 15)

    def test_without_the_section_only_price_bugs_count(self, config_dir: Path) -> None:
        text = (config_dir / "routing.toml").read_text(encoding="utf-8")
        _write(config_dir, "routing.toml", text[: text.index("# Great Deal policy")])
        policy = load_config(config_dir).great_deal_policy()
        assert (policy.targets, policy.community) == ((), None)

    @pytest.mark.parametrize(
        ("old", "new", "where"),
        [
            ("min_purchase_comments = 2", "min_purchase_comments = 0", "min_purchase_comments"),
            ("min_purchase_comments = 2", 'min_purchase_comments = "2"', "min_purchase_comments"),
            ("window_minutes = 15", "window_minutes = 2000", "window_minutes"),
            ('max_price = "1500.00"', "max_price = 1500.0", "targets[0].max_price"),
            ('max_price = "1500.00"', 'max_price = "0"', "targets[0].max_price"),
            (
                'market = "BR"\nproduct_keys = ["title',
                'market = "XX"\nproduct_keys = ["title',
                "market",
            ),
            ('id = "console-example"', 'id = "Console"', "targets[0].id"),
        ],
    )
    def test_invalid_values_point_at_the_key(
        self, config_dir: Path, old: str, new: str, where: str
    ) -> None:
        text = (config_dir / "routing.toml").read_text(encoding="utf-8")
        assert text.count(old) == 1
        _write(config_dir, "routing.toml", text.replace(old, new))
        message = _error(config_dir)
        assert message.startswith("routing.toml: great_deals.")
        assert where in message

    def test_targets_alone_without_the_community_signal(self, config_dir: Path) -> None:
        text = (config_dir / "routing.toml").read_text(encoding="utf-8")
        for line in (
            'purchase_words = ["comprei", "peguei", "garanti", "consegui", "comprado", '
            '"pedido feito"]\n',
            "min_purchase_comments = 2\n",
            "window_minutes = 15\n",
        ):
            assert text.count(line) == 1
            text = text.replace(line, "")
        _write(config_dir, "routing.toml", text)
        policy = load_config(config_dir).great_deal_policy()
        assert ([t.id for t in policy.targets], policy.community) == (["console-example"], None)

    def test_community_keys_go_together(self, config_dir: Path) -> None:
        text = (config_dir / "routing.toml").read_text(encoding="utf-8")
        _write(config_dir, "routing.toml", text.replace("window_minutes = 15\n", ""))
        assert "go together" in _error(config_dir)

    def test_a_purchase_word_without_letters_fails_at_load_time(self, config_dir: Path) -> None:
        text = (config_dir / "routing.toml").read_text(encoding="utf-8")
        _write(config_dir, "routing.toml", text.replace('"comprado"', '"!!!"'))
        message = _error(config_dir)
        assert message.startswith("routing.toml: great_deals")
        assert "no letters" in message

    def test_price_drop_section(self, config_dir: Path) -> None:
        text = (config_dir / "routing.toml").read_text(encoding="utf-8")
        extra = '\n[great_deals.price_drop]\nmin_drop_percent = "25"\nmin_samples = 3\n'
        _write(
            config_dir,
            "routing.toml",
            text.replace("[[great_deals.targets]]", extra.lstrip() + "\n[[great_deals.targets]]"),
        )
        drop = load_config(config_dir).great_deal_policy().price_drop
        assert drop is not None
        assert (drop.min_drop_percent, drop.min_samples, drop.lookback_days) == (
            Decimal("25"),
            3,
            90,
        )

    @pytest.mark.parametrize(
        ("body", "where"),
        [
            ('min_drop_percent = "0"\nmin_samples = 3', "min_drop_percent"),
            ("min_drop_percent = 25.5\nmin_samples = 3", "min_drop_percent"),
            ('min_drop_percent = "25"\nmin_samples = 0', "min_samples"),
            ('min_drop_percent = "25"\nmin_samples = 3\nlookback_days = 0', "lookback_days"),
            ('min_drop_percent = "25"', "min_samples"),
        ],
    )
    def test_invalid_price_drop_points_at_the_key(
        self, config_dir: Path, body: str, where: str
    ) -> None:
        text = (config_dir / "routing.toml").read_text(encoding="utf-8")
        section = f"[great_deals.price_drop]\n{body}\n\n[[great_deals.targets]]"
        _write(config_dir, "routing.toml", text.replace("[[great_deals.targets]]", section))
        message = _error(config_dir)
        assert message.startswith("routing.toml: great_deals.price_drop")
        assert where in message

    def test_duplicate_target_ids(self, config_dir: Path) -> None:
        text = (config_dir / "routing.toml").read_text(encoding="utf-8")
        target = text[text.index("[[great_deals.targets]]") :]
        _write(config_dir, "routing.toml", text + "\n" + target)
        assert "target" in _error(config_dir)


@pytest.mark.unit
class TestAnomalySection:
    """curated.toml [anomaly] (ADR 0004, #33)."""

    @pytest.mark.parametrize(
        ("old", "new", "where"),
        [
            ('min_drop_percent = "35"', 'min_drop_percent = "0"', "anomaly.min_drop_percent"),
            ('min_drop_percent = "35"', 'min_drop_percent = "100"', "anomaly.min_drop_percent"),
            ('min_drop_percent = "35"', "min_drop_percent = 35.0", "anomaly.min_drop_percent"),
            ("min_samples = 5", "min_samples = 0", "anomaly.min_samples"),
            ("min_samples = 5", 'min_samples = "5"', "anomaly.min_samples"),
            ("lookback_days = 90", "lookback_days = 0", "anomaly.lookback_days"),
            ("lookback_days = 90", "lookback_days = 90\nsurprise = 1", "anomaly.surprise"),
        ],
    )
    def test_invalid_values_point_at_the_key(
        self, config_dir: Path, old: str, new: str, where: str
    ) -> None:
        text = (config_dir / "curated.toml").read_text(encoding="utf-8")
        assert text.count(old) == 1
        _write(config_dir, "curated.toml", text.replace(old, new))
        message = _error(config_dir)
        assert message.startswith("curated.toml: ")
        assert where in message


@pytest.mark.unit
class TestWatchesFile:
    """Optional watches.toml (ADR 0068, amending ADR 0025)."""

    def test_missing_watches_file_loads_empty(self, config_dir: Path) -> None:
        (config_dir / "watches.toml").unlink()
        loaded = load_config(config_dir)
        assert loaded.watches == ()
        assert loaded.watch_rules() == ()

    def test_valid_watches_file_builds_domain_rules(self, config_dir: Path) -> None:
        loaded = load_config(config_dir)
        rules = loaded.watch_rules()
        assert len(rules) == 1
        assert rules[0].id == "example-running-shoe"
        assert rules[0].required_words == ("example", "running shoe")
        assert rules[0].excluded_words == ("kids", "laces")
        assert rules[0].destinations == ("personal-resale",)

    def test_unknown_destination_fails_at_load_time(self, config_dir: Path) -> None:
        text = (config_dir / "watches.toml").read_text(encoding="utf-8")
        _write(config_dir, "watches.toml", text.replace("personal-resale", "ghost-dest"))
        message = _error(config_dir)
        assert "watches.toml" in message
        assert "ghost-dest" in message

    def test_unknown_niche_fails_at_load_time(self, config_dir: Path) -> None:
        text = (config_dir / "watches.toml").read_text(encoding="utf-8")
        _write(config_dir, "watches.toml", text.replace('["fashion"]', '["mars"]'))
        message = _error(config_dir)
        assert "watches.toml" in message
        assert "mars" in message

    def test_duplicate_watch_ids_and_niches_fail(self, config_dir: Path) -> None:
        text = (config_dir / "watches.toml").read_text(encoding="utf-8")
        _write(config_dir, "watches.toml", text + "\n" + text)
        assert "watches.toml" in _error(config_dir)
        _write(config_dir, "watches.toml", text.replace('["fashion"]', '["fashion", "fashion"]'))
        assert "niches" in _error(config_dir)
        _write(config_dir, "watches.toml", text + '\nretailers = ["nike", "nike"]\n')
        assert "retailers" in _error(config_dir)

    def test_symlink_outside_config_dir_is_refused(self, config_dir: Path, tmp_path: Path) -> None:
        outside = tmp_path / "secret.toml"
        outside.write_text("watches = []\n", encoding="utf-8")
        (config_dir / "watches.toml").unlink()
        (config_dir / "watches.toml").symlink_to(outside)
        assert "outside" in _error(config_dir)
