"""Coupons read from a post's text, with their facts only (ADR 0070, ADR 0071).

``parse_coupons(text, posted_at=...)`` returns the Coupons a post announces, in text order (one
message per Coupon, ADR 0071). A Coupon needs all three facts, or it is not a Coupon:

- a **recognized store**, named in a line that says "cupom"/"cupons" ("🔥 Cupom Mercado Livre"); a
  store outside ``STORE_ALIASES`` is never guessed;
- a **discount**, in reais ("R$ 30 OFF") or in percent ("15% OFF"), with its optional minimum
  purchase ("acima de R$ 299", "em R$ 799") and the cap of a percentage ("limite R$ 50");
- a **code**: an upper-case token of 4 to 30 letters and digits, with at least one letter, never a
  URL nor a word such as "OFF". It follows the discount ("R$ 100 OFF em R$ 799: MELIMAIS") or comes
  on its own line ("Cupom: X").

So a raffle, a VIP group invitation or any other channel announcement never becomes a Coupon: it has
no store, no code or no discount. Nothing of the channel's text is kept, and the post's links are
never read.

A written validity applies to every Coupon of the post, in São Paulo time, from the post's time:
"válido até 20/12" is 23:59 of that day, "até 23h59" is that time on the post's day.
``coupon_page(store)`` is the store's own coupon page (approved by the owner on 2026-12-15), or
``None`` when the store has none: then only the code goes out (ADR 0071).

Pure and zero-I/O; standard library only (ADR 0013)."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal

from uirasu.domain.money import MARKET_BR, Money, MoneyError, parse_price

__all__ = [
    "STORE_ALIASES",
    "Coupon",
    "coupon_key",
    "coupon_page",
    "ended_codes",
    "parse_coupons",
    "says_ended",
]

# São Paulo time is UTC-3 all year since Brazil ended daylight saving time in 2019; a fixed
# offset needs no time-zone database (Windows has none without the tzdata package).
SAO_PAULO = timezone(timedelta(hours=-3), "America/Sao_Paulo")
_HUNDRED = Decimal(100)

# Folded alias (accents and case ignored, whole words) -> store id.
# A store must be here to have Coupons.
STORE_ALIASES: dict[str, str] = {
    "mercado livre": "mercado_livre",
    "meli": "mercado_livre",
    "amazon": "amazon",
    "kabum": "kabum",
    "magalu": "magalu",
    "magazine luiza": "magalu",
    "shopee": "shopee",
    "ifood": "ifood",
    "aliexpress": "aliexpress",
    "terabyte": "terabyte",
    "terabyteshop": "terabyte",
    "pichau": "pichau",
    "nike": "nike",
    "adidas": "adidas",
    "netshoes": "netshoes",
    "centauro": "centauro",
    "dafiti": "dafiti",
    "zattini": "zattini",
    "copag": "copag",
    "copag loja": "copag",
    "epoca cosmeticos": "epocacosmeticos",
    "amo beleza": "amobeleza",
    "pague menos": "paguemenos",
    "drogasil": "drogasil",
    "droga raia": "drogaraia",
    "drogaraia": "drogaraia",
    "casas bahia": "casasbahia",
    "ponto frio": "pontofrio",
    "extra": "extra",
    "vivo": "vivo",
    "asus": "asus",
    "telhanorte": "telhanorte",
    "loja do mecanico": "lojadomecanico",
    "nuuvem": "nuuvem",
    "gigantec": "gigantec",
    "shop samsung": "shopsamsung",
    "shopsamsung": "shopsamsung",
    "motorola": "motorola",
}

# The store's own page where its coupons are claimed, without affiliate
# (approved by the owner, 2026-12-15).
_COUPON_PAGES: dict[str, str] = {
    "mercado_livre": "https://www.mercadolivre.com.br/cupons",
}

_CODE_STOPWORDS = frozenset(
    {
        "OFF",
        "APP",
        "CUPOM",
        "CUPONS",
        "PIX",
        "FRETE",
        "GRATIS",
        "LINK",
        "BRL",
        "ATIVO",
        "LISTA",
        "SORTEIO",
        "VIP",
        "DISCORD",
    }
    | {
        "MERCADO",
        "LIVRE",
        "MELI",
        "AMAZON",
        "KABUM",
        "MAGALU",
        "SHOPEE",
        "IFOOD",
        "ALIEXPRESS",
        "TERABYTE",
        "PICHAU",
        "NIKE",
        "ADIDAS",
        "NETSHOES",
        "CENTAURO",
        "DAFITI",
        "ZATTINI",
        "COPAG",
        "EPOCA",
        "COSMETICOS",
        "DROGASIL",
        "DROGARAIA",
        "CASAS",
        "BAHIA",
        "EXTRA",
        "VIVO",
        "ASUS",
        "TELHANORTE",
        "NUUVEM",
    }
)
_CODE = r"(?=[A-Z0-9]*[A-Z])[A-Z0-9]{4,30}"
_CODE_RE = re.compile(rf"^{_CODE}$")
_MONEY = r"R\$\s?\d[\d.]*(?:,\d{1,2})?"
_DISCOUNT_RE = re.compile(rf"(?P<disc>{_MONEY}|\d{{1,2}}(?:[.,]\d+)?\s?%)\s*OFF", re.IGNORECASE)
_MINIMUM_RE = re.compile(
    rf"\b(?:acima\s+de|a\s+partir\s+de|em\s+compras\s+(?:a\s+partir\s+)?de|em)\s+(?P<min>{_MONEY})",
    re.IGNORECASE,
)
_CAP_RE = re.compile(rf"\blimit(?:e|ad[oa])\s+(?:de\s+|a\s+)?(?P<cap>{_MONEY})", re.IGNORECASE)
# The code(s) at the end of the line, after a colon or a dash: "...: MELIMAIS", "... - AAA111".
_CODES_AT_END_RE = re.compile(
    rf"(?::|\s[-\u2013])\s*(?P<codes>{_CODE}(?:\s*(?:,|/|\bou\b|\be\b)\s*{_CODE})*)\s*$"
)
# A code that opens the line, before its discount: "MELIO7N - R$ 25 OFF acima de R$ 159".
_CODE_FIRST_RE = re.compile(rf"^\W*(?P<code>{_CODE})\s*[-\u2013:]\s")
# "Cupom: X", "-Cupom X", "Código: X"; the code itself is case-sensitive,
# so "Cupom Mercado" is no code.
_CODE_LINE_RE = re.compile(rf"(?i:\b(?:cupom|c[oó]digo))\s*:?\s*(?P<code>{_CODE})\b")
# A source saying a coupon ended (an edited post or a comment), accents and case folded.
_ENDED_RE = re.compile(
    r"\b(?:esgotad[oa]s?|esgotou|expirad[oa]s?|expirou|encerrad[oa]s?|acabou"
    r"|nao\s+funciona|parou\s+de\s+funcionar|invalido)\b"
)
_COUPON_WORD_RE = re.compile(r"\bcupo(?:m|ns)\b")
_VALID_DATE_RE = re.compile(
    r"\bv[aá]lid[oa]s?\s+at[eé]\s+(?:o\s+dia\s+)?(\d{1,2})/(\d{1,2})\b", re.IGNORECASE
)
_VALID_TIME_RE = re.compile(r"\bat[eé]\s+(?:[aà]s\s+)?(\d{1,2})h(\d{2})?\b", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class Coupon:
    """A store's coupon: its code and discount, and the conditions the post states.

    ``discount`` is a ``Money`` amount ("R$ 30 OFF") or a ``Decimal`` percentage ("15% OFF");
    only a percentage has a ``cap``. ``valid_until`` is ``None`` when the post writes no validity.
    """

    store: str
    code: str
    discount: Money | Decimal
    minimum: Money | None = None
    cap: Money | None = None
    valid_until: datetime | None = None

    def __post_init__(self) -> None:
        if self.store not in STORE_ALIASES.values():
            raise ValueError(f"store must be a known store id, got {self.store!r}.")
        if not isinstance(self.code, str) or not _CODE_RE.fullmatch(self.code):
            raise ValueError(f"code must be 4-30 upper-case letters and digits, got {self.code!r}.")
        if isinstance(self.discount, Money):
            if not self.discount.is_positive or self.discount.currency != "BRL":
                raise ValueError("an amount discount must be positive BRL.")
            if self.cap is not None:
                raise ValueError("only a percentage discount has a cap.")
        elif isinstance(self.discount, Decimal):
            if not (self.discount.is_finite() and Decimal(0) < self.discount <= _HUNDRED):
                raise ValueError("a percentage discount must be above 0 and at most 100.")
        else:
            raise TypeError(
                f"discount must be Money or Decimal, got {type(self.discount).__name__}."
            )
        for name in ("minimum", "cap"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, Money) or not value.is_positive):
                raise ValueError(f"{name} must be positive Money or None.")
        if self.valid_until is not None and (
            not isinstance(self.valid_until, datetime) or self.valid_until.tzinfo is None
        ):
            raise ValueError("valid_until must be a timezone-aware datetime or None.")


def coupon_key(coupon: Coupon) -> tuple[str, str]:
    """What identifies a Coupon across posts and channels: its store and its code."""
    return coupon.store, coupon.code


def coupon_page(store: str) -> str | None:
    """The store's own coupon page, without affiliate, or ``None`` when it has none."""
    return _COUPON_PAGES.get(store)


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


def _store(lines: list[str]) -> str | None:
    """The store named in the first line that says "cupom"/"cupons" and names a known store."""
    for line in lines:
        folded = _fold(line)
        if not _COUPON_WORD_RE.search(folded):
            continue
        for alias, store in STORE_ALIASES.items():
            if re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", folded):
                return store
    return None


def _money(raw: str) -> Money | None:
    number = raw.replace("R$", "").replace(" ", "")
    if re.fullmatch(r"\d+\.\d{2}", number):  # "R$ 500.00": a decimal point, not a thousands dot
        number = number.replace(".", ",")
    try:
        value = parse_price(number, MARKET_BR)
    except MoneyError:
        return None
    return value if value.is_positive else None


def _discount(raw: str) -> Money | Decimal | None:
    if "%" not in raw:
        return _money(raw)
    percent = Decimal(
        raw.replace("%", "").replace(",", ".").strip()
    )  # the pattern holds digits only
    return percent if Decimal(0) < percent <= _HUNDRED else None


def _validity(text: str, posted_at: datetime) -> datetime | None:
    local = posted_at.astimezone(SAO_PAULO)
    if found := _VALID_DATE_RE.search(text):
        day, month = int(found.group(1)), int(found.group(2))
        try:
            when = datetime(local.year, month, day, 23, 59, tzinfo=SAO_PAULO)
        except ValueError:
            return None
        if when < local - timedelta(days=180):  # "até 05/01" posted in December is next year
            when = when.replace(year=local.year + 1)
        return when
    if found := _VALID_TIME_RE.search(text):
        hour, minute = int(found.group(1)), int(found.group(2) or 0)
        if hour > 23 or minute > 59:
            return None
        when = datetime.combine(local.date(), time(hour, minute), tzinfo=SAO_PAULO)
        return when if when > local else when + timedelta(days=1)  # "até 01h" posted at 23h
    return None


def _codes(line: str) -> list[str]:
    found = _CODES_AT_END_RE.search(line.rstrip())
    if found is not None:
        codes = re.findall(_CODE, found.group("codes"))
    elif first := _CODE_FIRST_RE.match(line):
        codes = [first.group("code")]
    else:
        return []
    return [c for c in codes if c not in _CODE_STOPWORDS]


def _terms(line: str) -> tuple[Money | Decimal, Money | None, Money | None] | None:
    """The discount of a line, with its minimum purchase and, for a percentage, its cap."""
    found = _DISCOUNT_RE.search(line)
    if found is None:
        return None
    discount = _discount(found.group("disc"))
    if discount is None:
        return None
    rest = line[found.end() :]
    minimum = _MINIMUM_RE.search(rest)
    cap = _CAP_RE.search(rest) if isinstance(discount, Decimal) else None
    return (
        discount,
        None if minimum is None else _money(minimum.group("min")),
        None if cap is None else _money(cap.group("cap")),
    )


def parse_coupons(text: str, *, posted_at: datetime) -> tuple[Coupon, ...]:
    """The Coupons a post's text announces, in text order; ``()`` when it announces none."""
    if not isinstance(text, str):
        raise TypeError(f"text must be a string, got {type(text).__name__}.")
    if not isinstance(posted_at, datetime) or posted_at.tzinfo is None:
        raise ValueError("posted_at must be a timezone-aware datetime.")
    lines = text.splitlines()
    store = _store(lines)
    if store is None:
        return ()
    valid_until = _validity(text, posted_at)
    found: list[Coupon] = []
    seen: set[str] = set()
    pending: tuple[Money | Decimal, Money | None, Money | None] | None = None
    for line in lines:
        terms = _terms(line)
        if terms is not None:
            codes = _codes(line)
            if not codes:
                pending = terms  # the code may come on a later line ("Cupom: X")
                continue
        elif pending is not None and (code_line := _CODE_LINE_RE.search(line)):
            terms = pending
            codes = [c for c in [code_line.group("code")] if c not in _CODE_STOPWORDS]
        else:
            continue
        pending = None
        discount, minimum, cap = terms
        for code in codes:
            if code not in seen:
                seen.add(code)
                found.append(Coupon(store, code, discount, minimum, cap, valid_until))
    return tuple(found)


def says_ended(text: str) -> bool:
    """Whether a text from the source (an edited post, a comment) says a coupon ended."""
    if not isinstance(text, str):
        raise TypeError(f"text must be a string, got {type(text).__name__}.")
    return _ENDED_RE.search(_fold(text)) is not None


def ended_codes(text: str, codes: Iterable[str]) -> frozenset[str] | None:
    """Which of ``codes`` a source text says ended: ``None`` when it says nothing ended, else the
    codes named on a line that says so (empty when none is named). Codes match as whole words, so
    "AAAA" is not "AAAAB"."""
    if not says_ended(text):
        return None
    wanted = tuple(codes)
    named: set[str] = set()
    for line in text.splitlines():
        if says_ended(line):
            upper = line.upper()
            named |= {c for c in wanted if re.search(rf"(?<![A-Z0-9]){c}(?![A-Z0-9])", upper)}
    return frozenset(named)
