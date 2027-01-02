"""SQLite adapters: price history, Offers by post, and persistent deduplication (#31, ADR 0014).

All three share one connection, migrated with ``sqlite_migrations.migrate``:

- ``SqlitePriceHistoryRepository`` honours the ``PriceHistoryRepository`` contract (ADR 0029):
  Discovered Products keep their first and last sighting and the newest title and market;
  recording is idempotent per (Product Key, Source, time, price); ``clean_observations`` excludes
  every Possible Price Bug (``exclude_from_baseline``) and returns one currency only, in SQL.
- ``SqliteOfferRepository`` honours the ``OfferRepository`` contract (ADR 0034, ADR 0038): each post
  is stored once with its Offer and seller data, its comments in arrival order, and one
  publication per Destination with the alert it carried.
- ``SqliteCouponRepository`` honours the ``CouponRepository`` contract (ADR 0071): one row per
  saved Coupon with its expiry, so "live" and "expired" are queries, and its publications.
- ``SqliteDeduplicator`` keeps the domain ``Deduplicator`` rule across restarts: an Offer is a
  duplicate when the same Product at the same price was admitted less than ``window`` before it.

Times are stored as UTC ISO 8601 text with microseconds, so text order is time order; amounts as
exact decimal text, with a normalized copy for equality (``10.0`` and ``10.00`` are one price).
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Context, Decimal, localcontext
from typing import Any

from uirasu.domain.coupon import Coupon
from uirasu.domain.great_deal import SourceComment
from uirasu.domain.money import Market, Money
from uirasu.domain.offer import Offer
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.domain.routing import AlertKind
from uirasu.domain.seller import SellerInfo
from uirasu.domain.url import AFFILIATE_SHORTENER_HOSTS, CanonicalUrl
from uirasu.ports.coupon_repository import (
    COUPON_DEFAULT_VALIDITY,
    StoredCoupon,
    UnknownCouponError,
)
from uirasu.ports.offer_repository import (
    Publication,
    PublishedAlert,
    StoredOffer,
    UnknownPostError,
    check_comments,
    check_seller,
)
from uirasu.ports.price_history import (
    DiscoveredProduct,
    PriceObservation,
    UnknownProductError,
    aware_utc,
    check_currency,
    title_words,
)
from uirasu.ports.source import check_ids

__all__ = [
    "SqliteCouponRepository",
    "SqliteDeduplicator",
    "SqliteOfferRepository",
    "SqlitePriceHistoryRepository",
]


_PERSONAL_ONLY = "personal_only:"  # no Product Key kind has this name


def _time(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="microseconds")


def _moment(text: str) -> datetime:
    return datetime.fromisoformat(text)


def _amount_key(amount: Decimal) -> str:
    with localcontext(Context(prec=100)):  # normalize() rounds to the context precision
        return f"{amount.normalize():f}"


def _key(product_key: ProductKey) -> str:
    return str(product_key)


def _product_key(text: str) -> ProductKey:
    kind, _, value = text.partition(":")
    return ProductKey(ProductKeyKind(kind), value)


def _market(country: str, currency: str, locale: str) -> Market:
    return Market(country=country, currency=currency, locale=locale)


def _offer_json(offer: Offer) -> str:
    return json.dumps(
        {
            "title": offer.title,
            "amount": str(offer.price.amount),
            "currency": offer.price.currency,
            "market": [offer.market.country, offer.market.currency, offer.market.locale],
            "product_key": _key(offer.product_key),
            "source": offer.source,
            "observed_at": _time(offer.observed_at),
            "url": None if offer.url is None else offer.url.value,
            "store": offer.store,
            "coupon": offer.coupon,
            "payment_terms": offer.payment_terms,
            "suggested_niche": offer.suggested_niche,
            "personal_only": offer.personal_only,
            "personal_only_reason": offer.personal_only_reason,
            "price_comparable": offer.price_comparable,
            "price_item_unknown": offer.price_item_unknown,
        },
        ensure_ascii=False,
        sort_keys=True,
    )


def _offer(text: str) -> Offer:
    data: dict[str, Any] = json.loads(text)
    return Offer(
        title=data["title"],
        price=Money(Decimal(data["amount"]), data["currency"]),
        market=_market(*data["market"]),
        product_key=_product_key(data["product_key"]),
        source=data["source"],
        observed_at=_moment(data["observed_at"]),
        url=None if data["url"] is None else CanonicalUrl.parse(data["url"]),
        store=data["store"],
        coupon=data["coupon"],
        payment_terms=data["payment_terms"],
        suggested_niche=data.get("suggested_niche"),  # absent before ADR 0098
        personal_only=data.get("personal_only", False),  # absent before ADR 0111
        personal_only_reason=data.get("personal_only_reason"),  # absent before ADR 0114
        price_comparable=data.get("price_comparable", False),  # absent before ADR 0118
        price_item_unknown=data.get("price_item_unknown", False),  # absent before ADR 0120
    )


def _seller_json(seller: SellerInfo | None) -> str | None:
    if seller is None:
        return None
    return json.dumps(
        {
            "name": seller.name,
            "rating": None if seller.rating is None else str(seller.rating),
            "sales": seller.sales,
            "official_store": seller.official_store,
        },
        ensure_ascii=False,
        sort_keys=True,
    )


def _seller(text: str | None) -> SellerInfo | None:
    if text is None:
        return None
    data: dict[str, Any] = json.loads(text)
    rating = data["rating"]
    return SellerInfo(
        name=data["name"],
        rating=None if rating is None else Decimal(rating),
        sales=data["sales"],
        official_store=data["official_store"],
    )


def _alert_row(
    alert: PublishedAlert,
) -> tuple[str, str | None, str | None, str | None, int | None, str | None]:
    median = alert.anomaly_median
    return (
        alert.kind.value,
        alert.curated_item_id,
        None if median is None else str(median.amount),
        None if median is None else median.currency,
        alert.anomaly_samples,
        alert.watch_rule_id,
    )


def _alert(
    kind: str | None,
    curated_item_id: str | None,
    amount: str | None,
    currency: str | None,
    samples: int | None,
    watch_rule_id: str | None = None,
) -> PublishedAlert | None:
    if kind is None:
        return None  # a publication recorded before migration 0002
    median = None if amount is None or currency is None else Money(Decimal(amount), currency)
    return PublishedAlert(AlertKind(kind), curated_item_id, median, samples, watch_rule_id)


def _transaction(connection: sqlite3.Connection) -> _Transaction:
    return _Transaction(connection)


class _Transaction:
    """``with`` block that runs in one explicit transaction (the connection is in autocommit)."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def __enter__(self) -> sqlite3.Connection:
        self._connection.execute("BEGIN IMMEDIATE")
        return self._connection

    def __exit__(self, kind: object, *_: object) -> None:
        self._connection.execute("ROLLBACK" if kind is not None else "COMMIT")


@dataclass
class SqlitePriceHistoryRepository:
    """PriceHistoryRepository on SQLite."""

    connection: sqlite3.Connection

    def upsert_product(
        self, product_key: ProductKey, title: str, market: Market, seen_at: datetime
    ) -> DiscoveredProduct:
        sighting = DiscoveredProduct(product_key, title, market, seen_at, seen_at)
        key, seen = _key(product_key), _time(sighting.last_seen)
        with _transaction(self.connection) as db:
            row = db.execute(
                "SELECT last_seen FROM discovered_products WHERE product_key = ?", (key,)
            ).fetchone()
            if row is None:
                db.execute(
                    "INSERT INTO discovered_products VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (key, title, market.country, market.currency, market.locale, seen, seen),
                )
            else:
                newest = seen >= row[0]
                db.execute(
                    "UPDATE discovered_products SET "
                    "title = CASE WHEN ? THEN ? ELSE title END, "
                    "market_country = CASE WHEN ? THEN ? ELSE market_country END, "
                    "market_currency = CASE WHEN ? THEN ? ELSE market_currency END, "
                    "market_locale = CASE WHEN ? THEN ? ELSE market_locale END, "
                    "first_seen = MIN(first_seen, ?), last_seen = MAX(last_seen, ?) "
                    "WHERE product_key = ?",
                    (
                        newest,
                        title,
                        newest,
                        market.country,
                        newest,
                        market.currency,
                        newest,
                        market.locale,
                        seen,
                        seen,
                        key,
                    ),
                )
        stored = self.get_product(product_key)
        if stored is None:  # pragma: no cover - the row was just written
            raise RuntimeError("the product was not stored.")
        return stored

    def get_product(self, product_key: ProductKey) -> DiscoveredProduct | None:
        if not isinstance(product_key, ProductKey):
            raise TypeError(f"expected ProductKey, got {type(product_key).__name__}.")
        row = self.connection.execute(
            "SELECT title, market_country, market_currency, market_locale, first_seen, last_seen "
            "FROM discovered_products WHERE product_key = ?",
            (_key(product_key),),
        ).fetchone()
        if row is None:
            return None
        title, country, currency, locale, first, last = row
        return DiscoveredProduct(
            product_key, title, _market(country, currency, locale), _moment(first), _moment(last)
        )

    def search_products(
        self, query: str, market: Market, *, limit: int
    ) -> tuple[DiscoveredProduct, ...]:
        words = title_words(query)
        if not words or limit <= 0:
            return ()
        rows = self.connection.execute(
            "SELECT product_key, title, first_seen, last_seen FROM discovered_products "
            "WHERE market_country=? AND market_currency=? AND market_locale=? "
            "ORDER BY last_seen DESC, product_key",
            (market.country, market.currency, market.locale),
        )
        found = []
        for key, title, first, last in rows:
            if words <= title_words(title):
                found.append(
                    DiscoveredProduct(
                        _product_key(key), title, market, _moment(first), _moment(last)
                    )
                )
                if len(found) == limit:
                    break
        return tuple(found)

    def latest_urls(
        self, keys: Iterable[ProductKey], market: Market
    ) -> Mapping[ProductKey, CanonicalUrl]:
        wanted = {_key(key): key for key in keys}
        if not wanted:
            return {}
        rows = self.connection.execute(
            "SELECT json_extract(offer, '$.product_key'), json_extract(offer, '$.url') "
            "FROM offer_posts WHERE json_extract(offer, '$.product_key') "
            "IN (SELECT value FROM json_each(?)) "
            "AND json_extract(offer, '$.market') = json_array(?, ?, ?) "
            "AND json_extract(offer, '$.url') IS NOT NULL "
            "ORDER BY posted_at DESC, rowid DESC",
            (json.dumps(list(wanted)), market.country, market.currency, market.locale),
        )
        links: dict[ProductKey, CanonicalUrl] = {}
        for raw_key, raw_url in rows:
            key = wanted[raw_key]
            if key in links:
                continue
            url = CanonicalUrl.parse(raw_url)
            if url.host not in AFFILIATE_SHORTENER_HOSTS:
                links[key] = url
                if len(links) == len(wanted):
                    break
        return links

    def record(self, observation: PriceObservation) -> bool:
        if not isinstance(observation, PriceObservation):
            raise TypeError(f"expected PriceObservation, got {type(observation).__name__}.")
        key = _key(observation.product_key)
        with _transaction(self.connection) as db:
            known = db.execute(
                "SELECT 1 FROM discovered_products WHERE product_key = ?", (key,)
            ).fetchone()
            if known is None:
                raise UnknownProductError(
                    f"upsert {observation.product_key} before recording prices."
                )
            cursor = db.execute(
                "INSERT OR IGNORE INTO price_observations "
                "(product_key, source, observed_at, amount, amount_key, currency, "
                "exclude_from_baseline) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    key,
                    observation.source,
                    _time(observation.observed_at),
                    str(observation.price.amount),
                    _amount_key(observation.price.amount),
                    observation.price.currency,
                    int(observation.exclude_from_baseline),
                ),
            )
        return cursor.rowcount == 1

    @staticmethod
    def _identity(observation: PriceObservation) -> tuple[str, str, str, str, str]:
        """The columns that make two observations the same one (a unique index)."""
        return (
            _key(observation.product_key),
            observation.source,
            _time(observation.observed_at),
            _amount_key(observation.price.amount),
            observation.price.currency,
        )

    def exclude(self, observation: PriceObservation) -> bool:
        cursor = self.connection.execute(
            "UPDATE price_observations SET exclude_from_baseline = 1 "
            "WHERE product_key = ? AND source = ? AND observed_at = ? AND amount_key = ? "
            "AND currency = ? AND exclude_from_baseline = 0",
            self._identity(observation),
        )
        return cursor.rowcount == 1

    def is_excluded(self, observation: PriceObservation) -> bool:
        row = self.connection.execute(
            "SELECT exclude_from_baseline FROM price_observations "
            "WHERE product_key = ? AND source = ? AND observed_at = ? AND amount_key = ? "
            "AND currency = ?",
            self._identity(observation),
        ).fetchone()
        return row is not None and bool(row[0])

    def first_sightings(self) -> dict[ProductKey, dict[str, datetime]]:
        """Earliest observation per product and source, regardless of baseline eligibility."""
        result: dict[ProductKey, dict[str, datetime]] = {}
        rows = self.connection.execute(
            "SELECT product_key, source, MIN(observed_at) FROM price_observations "
            "GROUP BY product_key, source"
        )
        for key, source, time in rows:
            result.setdefault(_product_key(key), {})[source] = _moment(time)
        return result

    def clean_observations(
        self, product_key: ProductKey, currency: str, *, since: datetime | None = None
    ) -> tuple[PriceObservation, ...]:
        check_currency(currency)
        start = "" if since is None else _time(aware_utc(since, "since"))
        rows = self.connection.execute(
            "SELECT source, observed_at, amount FROM price_observations "
            "WHERE product_key = ? AND currency = ? AND exclude_from_baseline = 0 "
            "AND observed_at >= ? ORDER BY observed_at, id",
            (_key(product_key), currency, start),
        ).fetchall()
        return tuple(
            PriceObservation(
                product_key, Money(Decimal(amount), currency), _moment(observed_at), source
            )
            for source, observed_at, amount in rows
        )


@dataclass
class SqliteOfferRepository:
    """OfferRepository on SQLite."""

    connection: sqlite3.Connection

    def save(
        self,
        source: str,
        post_id: str,
        posted_at: datetime,
        offer: Offer,
        seller: SellerInfo | None = None,
    ) -> bool:
        check_ids(source, post_id)
        moment = aware_utc(posted_at, "posted_at")
        if not isinstance(offer, Offer):
            raise ValueError(f"offer must be an Offer, got {type(offer).__name__}.")
        if offer.source != source:
            raise ValueError(f"offer.source {offer.source!r} does not match {source!r}.")
        check_seller(seller)
        cursor = self.connection.execute(
            "INSERT OR IGNORE INTO offer_posts (source, post_id, posted_at, offer, seller) "
            "VALUES (?, ?, ?, ?, ?)",
            (source, post_id, _time(moment), _offer_json(offer), _seller_json(seller)),
        )
        return cursor.rowcount == 1

    def get(self, source: str, post_id: str) -> StoredOffer | None:
        check_ids(source, post_id)
        row = self.connection.execute(
            "SELECT posted_at, offer, admitted, seller FROM offer_posts "
            "WHERE source = ? AND post_id = ?",
            (source, post_id),
        ).fetchone()
        if row is None:
            return None
        publications = tuple(
            Publication(destination, publication, _moment(at), _alert(*alert))
            for destination, publication, at, *alert in self.connection.execute(
                "SELECT p.destination_id, p.publication_id, p.published_at, a.kind, "
                "a.curated_item_id, a.anomaly_amount, a.anomaly_currency, a.anomaly_samples, "
                "a.watch_rule_id "
                "FROM publications AS p LEFT JOIN publication_alerts AS a ON a.publication = p.id "
                "WHERE p.source = ? AND p.post_id = ? ORDER BY p.id",
                (source, post_id),
            )
        )
        comments = tuple(
            SourceComment(_moment(at), text)
            for at, text in self.connection.execute(
                "SELECT posted_at, text FROM post_comments WHERE source = ? AND post_id = ? "
                "ORDER BY id",
                (source, post_id),
            )
        )
        return StoredOffer(
            source,
            post_id,
            _moment(row[0]),
            _offer(row[1]),
            publications,
            bool(row[2]),
            _seller(row[3]),
            comments,
        )

    def personal_only_twins(self, offer: Offer, window: timedelta) -> tuple[StoredOffer, ...]:
        # No index covers this. The time of the post comes first, so the JSON of older posts is
        # never read (ADR 0111 has the measurement).
        rows = self.connection.execute(
            "SELECT source, post_id FROM offer_posts WHERE posted_at > ? AND admitted = 1 "
            "AND json_extract(offer, '$.personal_only') = 1 "
            "AND json_extract(offer, '$.product_key') = ? ORDER BY rowid",
            (_time(offer.observed_at - window), _key(offer.product_key)),
        ).fetchall()
        posts = [post for row in rows if (post := self.get(*row)) is not None]
        return tuple(
            post
            for post in posts
            if post.offer.dedup_key == offer.dedup_key
            and abs(post.offer.observed_at - offer.observed_at) < window
        )

    def taken_over_by(
        self, source: str, post_id: str, publication: Publication
    ) -> tuple[str, str] | None:
        # A publication is taken over after it was recorded, so only later rows are read.
        row = self.connection.execute(
            "SELECT p.source, p.post_id FROM publications AS p "
            "JOIN offer_posts AS o ON o.source = p.source AND o.post_id = p.post_id "
            "WHERE p.id > (SELECT id FROM publications "
            "WHERE source = ? AND post_id = ? AND destination_id = ?) "
            "AND p.publication_id = ? AND p.destination_id = ? AND p.published_at = ? "
            "AND COALESCE(json_extract(o.offer, '$.personal_only'), 0) = 0 ORDER BY p.id LIMIT 1",
            (
                source,
                post_id,
                publication.destination_id,
                publication.publication_id,
                publication.destination_id,
                _time(publication.published_at),
            ),
        ).fetchone()
        return None if row is None else (row[0], row[1])

    def add_comments(self, source: str, post_id: str, comments: Iterable[SourceComment]) -> None:
        check_ids(source, post_id)
        new = check_comments(comments)
        with _transaction(self.connection) as db:
            known = db.execute(
                "SELECT 1 FROM offer_posts WHERE source = ? AND post_id = ?", (source, post_id)
            ).fetchone()
            if known is None:
                raise UnknownPostError(f"post {post_id!r} of {source!r} was never saved.")
            db.executemany(
                "INSERT INTO post_comments (source, post_id, posted_at, text) VALUES (?, ?, ?, ?)",
                [(source, post_id, _time(c.posted_at), c.text) for c in new],
            )

    def mark_admitted(self, source: str, post_id: str) -> None:
        check_ids(source, post_id)
        cursor = self.connection.execute(
            "UPDATE offer_posts SET admitted = 1 WHERE source = ? AND post_id = ?",
            (source, post_id),
        )
        if cursor.rowcount == 0:
            raise UnknownPostError(f"post {post_id!r} of {source!r} was never saved.")

    def add_publication(self, source: str, post_id: str, publication: Publication) -> bool:
        check_ids(source, post_id)
        if not isinstance(publication, Publication):
            raise ValueError(f"expected Publication, got {type(publication).__name__}.")
        with _transaction(self.connection) as db:
            known = db.execute(
                "SELECT 1 FROM offer_posts WHERE source = ? AND post_id = ?", (source, post_id)
            ).fetchone()
            if known is None:
                raise UnknownPostError(f"post {post_id!r} of {source!r} was never saved.")
            cursor = db.execute(
                "INSERT OR IGNORE INTO publications "
                "(source, post_id, destination_id, publication_id, published_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    source,
                    post_id,
                    publication.destination_id,
                    publication.publication_id,
                    _time(publication.published_at),
                ),
            )
            added = cursor.rowcount == 1
            if added and publication.alert is not None:
                db.execute(
                    "INSERT INTO publication_alerts (publication, kind, curated_item_id, "
                    "anomaly_amount, anomaly_currency, anomaly_samples, watch_rule_id) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (cursor.lastrowid, *_alert_row(publication.alert)),
                )
        return added


@dataclass
class SqliteDeduplicator:
    """The domain Deduplicator rule, kept in SQLite so it survives restarts.

    An Offer marked personal only (ADR 0111) has a row of its own, under a prefixed product key,
    so the table needs no migration.
    """

    connection: sqlite3.Connection
    window: timedelta

    def __post_init__(self) -> None:
        if not isinstance(self.window, timedelta) or self.window <= timedelta(0):
            raise ValueError("window must be a positive timedelta.")

    @staticmethod
    def _row_key(offer: Offer, personal_only: bool) -> tuple[str, str, str]:
        if not isinstance(offer, Offer):
            raise TypeError(f"expected Offer, got {type(offer).__name__}.")
        key = f"{_PERSONAL_ONLY}{offer.product_key}" if personal_only else _key(offer.product_key)
        return (key, _amount_key(offer.price.amount), offer.price.currency)

    def is_duplicate(self, offer: Offer) -> bool:
        """Whether ``offer`` would be dropped now (does not change any state)."""
        return self._recent(offer, False) or (offer.personal_only and self._recent(offer, True))

    def has_personal_only_twin(self, offer: Offer) -> bool:
        """Whether the same Product at the same price was admitted as personal only (ADR 0111)."""
        return self._recent(offer, True)

    def _recent(self, offer: Offer, personal_only: bool) -> bool:
        row = self.connection.execute(
            "SELECT admitted_at FROM dedup_admissions "
            "WHERE product_key = ? AND amount_key = ? AND currency = ?",
            self._row_key(offer, personal_only),
        ).fetchone()
        return row is not None and offer.observed_at < _moment(row[0]) + self.window

    def admit(self, offer: Offer) -> bool:
        """Record ``offer`` and return ``True`` when new, ``False`` when a duplicate."""
        with _transaction(self.connection):
            if self.is_duplicate(offer):
                return False
            self.connection.execute(
                "INSERT INTO dedup_admissions VALUES (?, ?, ?, ?) "
                "ON CONFLICT (product_key, amount_key, currency) "
                "DO UPDATE SET admitted_at = excluded.admitted_at",
                (*self._row_key(offer, offer.personal_only), _time(offer.observed_at)),
            )
        return True

    def prune(self, now: datetime) -> int:
        """Forget every key admitted a full window before ``now`` (the caller's clock)."""
        cutoff = _time(aware_utc(now, "now") - self.window)
        cursor = self.connection.execute(
            "DELETE FROM dedup_admissions WHERE admitted_at <= ?", (cutoff,)
        )
        return cursor.rowcount

    def __len__(self) -> int:
        return int(self.connection.execute("SELECT COUNT(*) FROM dedup_admissions").fetchone()[0])


_COUPON_COLUMNS = (
    "id, store, code, discount_kind, discount, minimum, cap, valid_until, source, post_id, "
    "first_seen, ended_at"
)


class SqliteCouponRepository:
    """``CouponRepository`` in SQLite (ADR 0071): one row per saved Coupon, and its publications."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def save(self, coupon: Coupon, *, source: str, post_id: str, seen_at: datetime) -> StoredCoupon:
        if not isinstance(coupon, Coupon):
            raise TypeError(f"expected Coupon, got {type(coupon).__name__}.")
        check_ids(source, post_id)
        seen = aware_utc(seen_at, "seen_at")
        percent = isinstance(coupon.discount, Decimal)
        discount = (
            coupon.discount if isinstance(coupon.discount, Decimal) else coupon.discount.amount
        )
        with _transaction(self.connection) as db:
            cursor = db.execute(
                "INSERT INTO coupons (store, code, discount_kind, discount, minimum, cap, "
                "valid_until, source, post_id, first_seen, expires_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    coupon.store,
                    coupon.code,
                    "percent" if percent else "amount",
                    str(discount),
                    None if coupon.minimum is None else str(coupon.minimum.amount),
                    None if coupon.cap is None else str(coupon.cap.amount),
                    None if coupon.valid_until is None else _time(coupon.valid_until),
                    source,
                    post_id,
                    _time(seen),
                    _time(
                        seen + COUPON_DEFAULT_VALIDITY
                        if coupon.valid_until is None
                        else coupon.valid_until
                    ),
                ),
            )
        return StoredCoupon(int(cursor.lastrowid or 0), coupon, source, post_id, seen)

    def _rows(self, where: str, params: tuple[object, ...]) -> tuple[StoredCoupon, ...]:
        rows = self.connection.execute(
            # ``where`` is always one of this class's constant clauses; values go in ``params``.
            f"SELECT {_COUPON_COLUMNS} FROM coupons WHERE {where} ORDER BY id",  # noqa: S608
            params,
        ).fetchall()
        return tuple(self._stored(row) for row in rows)

    def _stored(self, row: tuple[Any, ...]) -> StoredCoupon:
        (
            cid,
            store,
            code,
            kind,
            discount,
            minimum,
            cap,
            valid_until,
            source,
            post_id,
            seen,
            ended,
        ) = row

        def brl(text: str | None) -> Money | None:
            return None if text is None else Money(Decimal(text), "BRL")

        coupon = Coupon(
            store=store,
            code=code,
            discount=Decimal(discount) if kind == "percent" else Money(Decimal(discount), "BRL"),
            minimum=brl(minimum),
            cap=brl(cap),
            valid_until=None if valid_until is None else _moment(valid_until),
        )
        publications = tuple(
            Publication(destination, publication, _moment(published))
            for destination, publication, published in self.connection.execute(
                "SELECT destination_id, publication_id, published_at FROM coupon_publications "
                "WHERE coupon = ? ORDER BY id",
                (cid,),
            )
        )
        return StoredCoupon(
            cid,
            coupon,
            source,
            post_id,
            _moment(seen),
            None if ended is None else _moment(ended),
            publications,
        )

    def find_live(self, store: str, code: str, now: datetime) -> StoredCoupon | None:
        moment = _time(aware_utc(now, "now"))
        found = self._rows(
            "store = ? AND code = ? AND ended_at IS NULL AND expires_at > ?", (store, code, moment)
        )
        return found[-1] if found else None

    def _require(self, db: sqlite3.Connection, coupon_id: int) -> None:
        if db.execute("SELECT 1 FROM coupons WHERE id = ?", (coupon_id,)).fetchone() is None:
            raise UnknownCouponError(f"no Coupon {coupon_id}.")

    def add_publication(self, coupon_id: int, publication: Publication) -> None:
        if not isinstance(publication, Publication):
            raise TypeError(f"expected Publication, got {type(publication).__name__}.")
        with _transaction(self.connection) as db:
            self._require(db, coupon_id)
            db.execute(
                "INSERT INTO coupon_publications "
                "(coupon, destination_id, publication_id, published_at) VALUES (?, ?, ?, ?)",
                (
                    coupon_id,
                    publication.destination_id,
                    publication.publication_id,
                    _time(publication.published_at),
                ),
            )

    def by_post(self, source: str, post_id: str) -> tuple[StoredCoupon, ...]:
        return self._rows("source = ? AND post_id = ?", (source, post_id))

    def expired(self, now: datetime) -> tuple[StoredCoupon, ...]:
        return self._rows("ended_at IS NULL AND expires_at <= ?", (_time(aware_utc(now, "now")),))

    def end(self, coupon_id: int, at: datetime) -> None:
        moment = _time(aware_utc(at, "at"))
        with _transaction(self.connection) as db:
            self._require(db, coupon_id)
            db.execute(
                "UPDATE coupons SET ended_at = ? WHERE id = ? AND ended_at IS NULL",
                (moment, coupon_id),
            )
