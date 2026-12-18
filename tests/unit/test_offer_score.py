"""Offer Score: scales, renormalization, breakdown and configuration (ADR 0048, ADR 0059)."""

import itertools
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.config.loader import ConfigError
from uirasu.config.scoring import load_score_rules
from uirasu.domain.offer_score import (
    Criterion,
    CriterionScore,
    ScoreInputs,
    ScoreRules,
    ScoreWeights,
    score_offer,
)
from uirasu.domain.seller import ReliabilityLevel

EXAMPLES = Path(__file__).parents[2] / "config/examples"
D = Decimal
VERIFIED = ReliabilityLevel.VERIFIED
CAUTION = ReliabilityLevel.CAUTION


@pytest.fixture(scope="module")
def rules() -> ScoreRules:
    return load_score_rules(EXAMPLES)


def full(**changes: object) -> ScoreInputs:
    base = ScoreInputs(D(25), VERIFIED, D(5), 1, "amazon")
    return replace(base, **changes)


# --- The documented example -------------------------------------------------------------------


def test_every_criterion_known(rules):
    score = score_offer(full(), rules)
    assert score.breakdown == (
        CriterionScore(Criterion.DISCOUNT, D(50), D(40), D(20)),
        CriterionScore(Criterion.SELLER_RELIABILITY, D(100), D(25), D(25)),
        CriterionScore(Criterion.COMMISSION_RATE, D(50), D(15), D("7.5")),
        CriterionScore(Criterion.COMMUNITY_SIGNAL, D(50), D("12.5"), D("6.25")),
        CriterionScore(Criterion.STORE, D(80), D("7.5"), D(6)),
    )
    assert score.total == D("64.75")
    assert score.missing == ()


def test_missing_criteria_are_left_out_and_weights_renormalized(rules):
    score = score_offer(ScoreInputs(discount_percent=D(25), seller_reliability=VERIFIED), rules)
    assert score.missing == (
        Criterion.COMMISSION_RATE,
        Criterion.COMMUNITY_SIGNAL,
        Criterion.STORE,
    )
    assert [line.criterion for line in score.breakdown] == [
        Criterion.DISCOUNT,
        Criterion.SELLER_RELIABILITY,
    ]
    assert score.of(Criterion.DISCOUNT).weight == D(40) * 100 / 65
    assert score.of(Criterion.SELLER_RELIABILITY).weight == D(25) * 100 / 65
    assert score.of(Criterion.STORE) is None
    assert round(score.total, 6) == round(D(4500) / 65, 6)


def test_a_perfect_offer_with_little_data_is_not_penalized(rules):
    assert score_offer(ScoreInputs(commission_percent=D(10)), rules).total == 100


def test_no_data_scores_zero(rules):
    score = score_offer(ScoreInputs(), rules)
    assert score.total == 0
    assert isinstance(score.total, Decimal)
    assert score.breakdown == ()
    assert score.missing == tuple(Criterion)


def test_only_zero_weight_criteria_known_scores_zero():
    weights = ScoreWeights(D(100), D(0), D(0), D(0), D(0))
    score = score_offer(ScoreInputs(commission_percent=D(10)), ScoreRules(weights))
    assert score.total == 0
    assert score.of(Criterion.COMMISSION_RATE) == CriterionScore(
        Criterion.COMMISSION_RATE, D(100), D(0), D(0)
    )


# --- Each scale (ADR 0059) --------------------------------------------------------------------


def sub(rules: ScoreRules, criterion: Criterion, **inputs: object) -> Decimal:
    line = score_offer(ScoreInputs(**inputs), rules).of(criterion)
    assert line is not None
    return line.sub_score


@pytest.mark.parametrize(
    ("percent", "expected"),
    [("-10", 0), ("0", 0), ("0.5", 1), ("25", 50), ("49.5", 99), ("50", 100), ("80", 100)],
)
def test_discount_scale(rules, percent, expected):
    assert sub(rules, Criterion.DISCOUNT, discount_percent=D(percent)) == expected


@pytest.mark.parametrize(
    ("percent", "expected"),
    [("0", 0), ("0.1", 1), ("5", 50), ("9.9", 99), ("10", 100), ("35", 100)],
)
def test_commission_scale(rules, percent, expected):
    assert sub(rules, Criterion.COMMISSION_RATE, commission_percent=D(percent)) == expected


@pytest.mark.parametrize(("comments", "expected"), [(0, 0), (1, 50), (2, 100), (9, 100)])
def test_community_scale(rules, comments, expected):
    assert sub(rules, Criterion.COMMUNITY_SIGNAL, purchase_comments=comments) == expected


def test_seller_levels(rules):
    assert sub(rules, Criterion.SELLER_RELIABILITY, seller_reliability=VERIFIED) == 100
    assert sub(rules, Criterion.SELLER_RELIABILITY, seller_reliability=CAUTION) == 20
    unreported = score_offer(ScoreInputs(seller_reliability=ReliabilityLevel.UNREPORTED), rules)
    assert unreported.missing == tuple(Criterion)


def test_store_points(rules):
    assert sub(rules, Criterion.STORE, store="kabum") == 60
    unknown = score_offer(ScoreInputs(store="unlisted"), rules)
    assert Criterion.STORE in unknown.missing


def test_scales_follow_the_rules():
    weights = ScoreWeights(D(20), D(20), D(20), D(20), D(20))
    rules = ScoreRules(
        weights,
        discount_full_at=D(20),
        verified_points=D(90),
        caution_points=D(10),
        commission_full_at=D(4),
        community_full_at=4,
        store_points={"shop": D(30)},
    )
    score = score_offer(ScoreInputs(D(10), CAUTION, D(1), 1, "shop"), rules)
    assert [line.sub_score for line in score.breakdown] == [D(50), D(10), D(25), D(25), D(30)]
    assert score.total == D(28)


# --- Properties (issue #145) ------------------------------------------------------------------

PERCENT = st.decimals(-20, 120, places=2)
COMMENTS = st.integers(0, 10)
LEVELS = st.sampled_from(list(ReliabilityLevel))
STORES = st.sampled_from(["amazon", "mercado_livre", "kabum", "unlisted"])


@st.composite
def weights(draw: st.DrawFn) -> ScoreWeights:
    cuts = sorted(draw(st.lists(st.decimals(0, 100, places=2), min_size=4, max_size=4)))
    edges = [D(0), *cuts, D(100)]
    return ScoreWeights(*(b - a for a, b in itertools.pairwise(edges)))


@st.composite
def inputs(draw: st.DrawFn) -> ScoreInputs:
    def maybe(strategy):
        return draw(st.none() | strategy)

    return ScoreInputs(
        maybe(PERCENT), maybe(LEVELS), maybe(st.decimals(0, 120, places=2)), maybe(COMMENTS),
        maybe(STORES),
    )  # fmt: skip


@given(weights(), inputs())
def test_total_is_within_0_and_100(w, given_inputs):
    rules = ScoreRules(w, store_points={"amazon": D(80), "kabum": D(0)})
    score = score_offer(given_inputs, rules)
    assert 0 <= score.total <= 100
    assert len(score.breakdown) + len(score.missing) == len(Criterion)


ORDERED_CHANGES = [
    ("discount_percent", PERCENT),
    ("commission_percent", st.decimals(0, 120, places=2)),
    ("purchase_comments", COMMENTS),
    ("seller_reliability", st.sampled_from([CAUTION, VERIFIED])),
    ("store", st.sampled_from(["kabum", "mercado_livre", "amazon"])),
]
STORE_RANK = {"kabum": 0, "mercado_livre": 1, "amazon": 2}
LEVEL_RANK = {CAUTION: 0, VERIFIED: 1}


@pytest.mark.parametrize(("name", "values"), ORDERED_CHANGES, ids=[n for n, _ in ORDERED_CHANGES])
@given(data=st.data(), w=weights(), base=inputs())
def test_monotonic_in_each_criterion(rules, name, values, data, w, base):
    a, b = data.draw(values), data.draw(values)
    rank = STORE_RANK if name == "store" else LEVEL_RANK if name == "seller_reliability" else None
    low, high = sorted((a, b), key=(lambda v: rank[v]) if rank else None)
    scaled = replace(rules, weights=w)
    before = score_offer(replace(base, **{name: low}), scaled)
    after = score_offer(replace(base, **{name: high}), scaled)
    assert before.total <= after.total


# --- Validation -------------------------------------------------------------------------------


@pytest.mark.parametrize("value", [D("-0.01"), D("100.01"), D("NaN"), D("Infinity"), 1.0])
def test_invalid_weight(value):
    with pytest.raises(ValueError, match=r"^store must be a finite Decimal from 0 to 100$"):
        ScoreWeights(D(0), D(0), D(0), D(100), value)


def test_weights_must_total_exactly_100():
    with pytest.raises(ValueError, match=r"^weights must sum to 100$"):
        ScoreWeights(D(100), D("1e-30"), D(0), D(0), D(0))
    with pytest.raises(ValueError, match=r"^weights must sum to 100$"):
        ScoreWeights(D(99), D(0), D(0), D(0), D(0))


def test_weight_lookup():
    w = ScoreWeights(D(10), D(20), D(30), D(15), D(25))
    assert [w.of(c) for c in Criterion] == [D(10), D(20), D(30), D(15), D(25)]


W = ScoreWeights(D(100), D(0), D(0), D(0), D(0))


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"weights": "100"}, "^weights must be ScoreWeights$"),
        ({"discount_full_at": D(0)}, "^discount_full_at must be a finite Decimal above 0$"),
        ({"discount_full_at": D("NaN")}, "^discount_full_at must be"),
        ({"discount_full_at": 50}, "^discount_full_at must be"),
        ({"commission_full_at": D("-1")}, "^commission_full_at must be"),
        ({"verified_points": D(101)}, "^verified_points must be"),
        ({"caution_points": D(-1)}, "^caution_points must be"),
        ({"caution_points": D(100), "verified_points": D(99)}, "^caution_points must not exceed"),
        ({"community_full_at": 0}, "^community_full_at must be an int of at least 1$"),
        ({"community_full_at": True}, "^community_full_at must be"),
        ({"community_full_at": D(2)}, "^community_full_at must be"),
        ({"store_points": {"": D(1)}}, "^store ids must be non-empty strings$"),
        ({"store_points": {1: D(1)}}, "^store ids must be"),
        ({"store_points": {"shop": D(101)}}, r"^store_points\['shop'\] must be"),
    ],
)
def test_invalid_rules(changes, message):
    with pytest.raises(ValueError, match=message):
        ScoreRules(**{"weights": W, **changes})


def test_smallest_scales_are_accepted():
    rules = ScoreRules(W, discount_full_at=D(1), commission_full_at=D(1), community_full_at=1)
    score = score_offer(ScoreInputs(D(1), purchase_comments=1), rules)
    assert score.of(Criterion.DISCOUNT).sub_score == 100
    assert score.of(Criterion.COMMUNITY_SIGNAL).sub_score == 100


def test_rules_accept_equal_seller_points_and_freeze_stores():
    points = {"shop": D(5)}
    rules = ScoreRules(W, verified_points=D(20), caution_points=D(20), store_points=points)
    points["shop"] = D(99)
    assert rules.store_points["shop"] == D(5)
    with pytest.raises(TypeError):
        rules.store_points["shop"] = D(1)  # type: ignore[index]


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"discount_percent": D("NaN")}, "^discount_percent must be a finite Decimal or None$"),
        ({"discount_percent": 5}, "^discount_percent must be"),
        ({"commission_percent": D("Infinity")}, "^commission_percent must be a finite"),
        ({"commission_percent": D("-0.1")}, "^commission_percent must not be negative$"),
        ({"seller_reliability": "verified"}, "^seller_reliability must be a ReliabilityLevel"),
        ({"purchase_comments": -1}, "^purchase_comments must be a non-negative int or None$"),
        ({"purchase_comments": True}, "^purchase_comments must be"),
        ({"purchase_comments": 1.0}, "^purchase_comments must be"),
        ({"store": 3}, "^store must be a string or None$"),
    ],
)
def test_invalid_inputs(changes, message):
    with pytest.raises(ValueError, match=message):
        ScoreInputs(**changes)


def test_negative_discount_is_allowed_and_scores_zero(rules):
    assert sub(rules, Criterion.DISCOUNT, discount_percent=D("-0.01")) == 0


# --- scoring.toml -----------------------------------------------------------------------------


def test_example_file(rules):
    assert rules.weights == ScoreWeights(D(40), D(25), D(15), D("12.5"), D("7.5"))
    assert (rules.discount_full_at, rules.commission_full_at) == (D(50), D(10))
    assert (rules.verified_points, rules.caution_points) == (D(100), D(20))
    assert rules.community_full_at == 2
    assert dict(rules.store_points) == {"amazon": D(80), "mercado_livre": D(70), "kabum": D(60)}


def write(tmp_path: Path, old: str, new: str) -> Path:
    text = (EXAMPLES / "scoring.toml").read_text(encoding="utf-8")
    assert old in text
    (tmp_path / "scoring.toml").write_text(text.replace(old, new), encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        ('discount = "40"', 'discount = "39"', "weights must sum to 100"),
        ('discount = "40"', "discount = 40.0", "weights.discount"),
        ('discount = "40"', "", "weights.discount"),
        ('discount = "40"', 'discount = "40"\nextra = "1"', "weights.extra"),
        ('full_at_percent = "50"', 'full_at_percent = "0"', "discount.full_at_percent"),
        ('caution = "20"', 'caution = "100.5"', "seller_reliability.caution"),
        ('verified = "100"', 'verified = "10"', "caution_points must not exceed"),
        ("full_at_comments = 2", "full_at_comments = 0", "community_signal.full_at_comments"),
        ("full_at_comments = 2", 'full_at_comments = "2"', "community_signal.full_at_comments"),
        ('kabum = "60"', '"Not An Id" = "60"', "store.points"),
        ("[commission_rate]", "[commission]", "commission"),
    ],
)
def test_bad_config(tmp_path, old, new, reason):
    with pytest.raises(ConfigError, match=r"^scoring\.toml: ") as error:
        load_score_rules(write(tmp_path, old, new))
    assert reason in str(error.value)


def test_store_section_is_optional(tmp_path):
    text = (EXAMPLES / "scoring.toml").read_text(encoding="utf-8")
    (tmp_path / "scoring.toml").write_text(text.split("[store.points]")[0], encoding="utf-8")
    assert dict(load_score_rules(tmp_path).store_points) == {}


def test_missing_file(tmp_path):
    with pytest.raises(ConfigError, match=r"^scoring\.toml: file not found"):
        load_score_rules(tmp_path)
