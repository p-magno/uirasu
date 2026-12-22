"""Stage 3 answers of the benchmark: asked live or read from a recording (ADRs 0008, 0020).

A recording is a JSON Lines file. The first line is the ``Origin`` (which model, where and when) and
every other line is one ``Answer``. Only ``ask`` creates answers, from a real provider.
"""

import asyncio
import hashlib
import json
import unicodedata
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from uirasu.config.enrichment import EnrichmentConfig
from uirasu.domain.money import MARKET_BR
from uirasu.domain.offer import Offer, OfferNormalizer, RawOffer
from uirasu.enrichment.openai_compatible import OpenAICompatible
from uirasu.gateway.client import EgressHttpGateway
from uirasu.gateway.ssrf import RedirectPolicy
from uirasu.ml.data import Sample
from uirasu.ports.enricher import EnrichmentError, ProviderLimitError
from uirasu.ports.http_client import HttpClient, HttpRequest, HttpResponse

# The synthetic data has titles only, so every request carries this same store and price.
STORE = "Loja Exemplo"
PRICE = "99,90"
# The gateway sends one request per second. Waiting here keeps that pause out of the latency.
PACE_SECONDS = 1.01

Failure = Literal["invalid_response", "refused", "timeout", "unknown_niche"]


class _Line(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, allow_inf_nan=False)


class RequestFacts(_Line):
    """What every request had in common. A recording made with other facts is out of date."""

    niches: tuple[str, ...]
    store: str
    price: str
    market: str


class Origin(_Line):
    model: str = Field(min_length=1)
    tag: str = Field(min_length=1)
    digest: str = Field(min_length=1)
    quantization: str = Field(min_length=1)
    machine: str = Field(min_length=1)
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    timeout_seconds: float
    request: RequestFacts


class Answer(_Line):
    """One title: a Niche, ``None`` when the model abstained, or the kind of failure."""

    id: str
    text_sha256: str
    niche: str | None
    failure: Failure | None
    confidence: float | None
    input_tokens: int | None = Field(ge=0)
    output_tokens: int | None = Field(ge=0)
    latency_ms: float = Field(gt=0)

    @model_validator(mode="after")
    def _one_outcome(self) -> "Answer":
        if self.niche is not None and self.failure is not None:
            raise ValueError("an answer has a niche or a failure, never both")
        return self


def request_facts(niches: Sequence[str]) -> RequestFacts:
    return RequestFacts(niches=tuple(niches), store=STORE, price=PRICE, market=MARKET_BR.country)


def text_hash(text: str) -> str:
    """SHA-256 of the title after Unicode and whitespace normalization."""
    normalized = " ".join(unicodedata.normalize("NFC", text).split())
    return hashlib.sha256(normalized.encode()).hexdigest()


def _offer(title: str) -> Offer:
    raw = RawOffer(
        title=title,
        price=PRICE,
        store=STORE,
        source="benchmark",
        observed_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    return OfferNormalizer(MARKET_BR).normalize(raw)


_LineT = TypeVar("_LineT", bound=_Line)


def _parse(kind: type[_LineT], line: str, where: str) -> _LineT:
    try:
        return kind.model_validate_json(line)
    except ValidationError as exc:
        problem = exc.errors()[0]
        field = ".".join(map(str, problem["loc"])) or "line"
        raise ValueError(f"{where}: {field}: {problem['msg']}") from exc


def _check_answers(
    path: Path, answers: Sequence[Answer], rows: Sequence[Sample], niches: Sequence[str]
) -> None:
    """The recording has exactly one answer per title, for the titles as they are now."""
    ids = [a.id for a in answers]
    repeated = sorted(i for i, count in Counter(ids).items() if count > 1)
    missing = sorted({r.id for r in rows} - set(ids))
    extra = sorted(set(ids) - {r.id for r in rows})
    for problem, found in (("repeated", repeated), ("missing", missing), ("extra", extra)):
        if found:
            raise ValueError(f"{path}: {len(found)} {problem} ids, such as {found[:5]}")
    hashes = {r.id: text_hash(r.text) for r in rows}
    for answer in answers:
        if answer.text_sha256 != hashes[answer.id]:
            raise ValueError(f"{path}: the title of {answer.id!r} changed, record it again")
        if answer.niche is not None and answer.niche not in niches:
            raise ValueError(f"{path}: {answer.id!r} has an unknown niche {answer.niche!r}")


def read_recording(
    path: Path, rows: Sequence[Sample], niches: Sequence[str]
) -> tuple[Origin, list[Answer]]:
    """Return one recorded answer per row, in order, or explain why the file does not fit."""
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines:
        raise ValueError(f"{path}: empty recording")
    origin = _parse(Origin, lines[0], f"{path}:1")
    answers = [_parse(Answer, line, f"{path}:{n}") for n, line in enumerate(lines[1:], 2)]
    if origin.request != request_facts(niches):
        raise ValueError(f"{path}: recorded with other niches, store or price, record it again")
    _check_answers(path, answers, rows, niches)
    by_id = {a.id: a for a in answers}
    return origin, [by_id[r.id] for r in rows]


class _Tap:
    """Keep the last response: the adapter hides why an answer was unusable."""

    def __init__(self, inner: HttpClient) -> None:
        self._inner = inner
        self.last: HttpResponse | None = None

    async def fetch(self, request: HttpRequest) -> HttpResponse:
        self.last = None
        self.last = await self._inner.fetch(request)
        return self.last


def _named_niche(body: bytes) -> object:
    """The Niche as the model wrote it. The adapter turns an unlisted one into ``None``."""
    return json.loads(json.loads(body)["choices"][0]["message"]["content"])["niche"]


def _tokens(response: HttpResponse | None) -> tuple[int | None, int | None]:
    """Unusable answers also cost tokens, so read the counts from the raw response."""
    try:
        usage = json.loads(response.body if response else b"")["usage"]
        counts = usage["prompt_tokens"], usage["completion_tokens"]
    except (ValueError, KeyError, TypeError):
        return None, None
    return counts if all(type(c) is int and c >= 0 for c in counts) else (None, None)


async def _ask_one(row: Sample, adapter: OpenAICompatible, tap: _Tap) -> Answer:
    niche: str | None = None
    confidence: float | None = None
    failure: Failure | None = None
    offer = _offer(row.text)
    start = perf_counter()
    try:
        result = await adapter.enrich(offer)
        elapsed = perf_counter() - start
    except EnrichmentError as error:
        elapsed = perf_counter() - start
        timed_out = tap.last is None and elapsed >= adapter.config.timeout_seconds
        if isinstance(error, ProviderLimitError) or (tap.last is None and not timed_out):
            raise ValueError(f"live run stopped at {row.id!r}: {error}") from error
        if timed_out:
            failure = "timeout"
        else:
            failure = "invalid_response" if tap.last and tap.last.ok else "refused"
    else:
        niche, confidence = result.niche, result.confidence
        if niche is None and tap.last and _named_niche(tap.last.body) is not None:
            failure = "unknown_niche"
    sent, received = _tokens(tap.last)
    return Answer(
        id=row.id,
        text_sha256=text_hash(row.text),
        niche=niche,
        failure=failure,
        confidence=confidence,
        input_tokens=sent,
        output_tokens=received,
        latency_ms=round(elapsed * 1000, 3),
    )


async def ask(
    rows: Sequence[Sample],
    settings: EnrichmentConfig,
    niches: Sequence[str],
    client: HttpClient,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> AsyncIterator[Answer]:
    """Ask about one title at a time with the real adapter, after one unrecorded warm-up.

    A rate limit or an unreachable provider stops the run: neither says anything about the model.
    """
    tap = _Tap(client)
    adapter = OpenAICompatible(tap, settings, tuple(niches))
    for number, row in enumerate([*rows[:1], *rows]):
        start = perf_counter()
        answer = await _ask_one(row, adapter, tap)
        if number:
            yield answer
        await sleep(max(0.0, PACE_SECONDS - (perf_counter() - start)))


def open_gateway(settings: EnrichmentConfig) -> AbstractAsyncContextManager[HttpClient]:
    """The same gateway settings the runner uses for the LLM (ADR 0103)."""
    return EgressHttpGateway(
        user_agent="Uirasu",
        product_token="Uirasu",  # noqa: S106 - the robots.txt product name, not a credential
        max_retries=0,
        loopback_base_url=settings.base_url,
        api_base_url=settings.base_url,
        redirect_policy=RedirectPolicy(max_hops=0),
    )


async def run_live(
    rows: Sequence[Sample], settings: EnrichmentConfig, origin: Origin, record: Path | None
) -> list[Answer]:
    """Ask every title. ``record`` is replaced only when the whole run ends."""
    answers = []
    async with open_gateway(settings) as client:
        replies = ask(rows, settings, origin.request.niches, client)
        if record is None:
            return [answer async for answer in replies]
        partial = record.with_name(record.name + ".partial")
        with partial.open("w", encoding="utf-8") as out:
            out.write(origin.model_dump_json() + "\n")
            async for answer in replies:
                out.write(answer.model_dump_json() + "\n")
                out.flush()
                answers.append(answer)
        partial.replace(record)
    return answers
