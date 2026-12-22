"""Rules, trained ML and recorded LLM on the same titles, 100% offline (ADR 0008)."""

import asyncio
import json
from argparse import Namespace
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager, nullcontext
from decimal import Decimal
from importlib import import_module
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from uirasu.config.enrichment import EnrichmentConfig
from uirasu.config.loader import load_config
from uirasu.domain.niche import UNCATEGORIZED
from uirasu.ml.data import Sample, read_data
from uirasu.ports.enricher import EnrichmentError
from uirasu.ports.http_client import (
    HttpRequest,
    HttpResponse,
    RateLimitExhaustedError,
    TransportError,
)

pytest.importorskip("sklearn")
pytest.importorskip("skops.io")
benchmark = import_module("uirasu.ml.benchmark")
llm = import_module("uirasu.ml.benchmark_llm")
cli = import_module("uirasu.ml.__main__")
pytestmark = pytest.mark.integration

DATA = Path("data/synthetic/niche_offers.jsonl")
RECORDED = Path("data/synthetic/llm_niche_recorded.jsonl")
DOCUMENT = Path("docs/ml-benchmark.md")
IDS = tuple(n.id for n in load_config("config/examples").niches)
ROWS = read_data(DATA, "niche")
TEST = [r for r in ROWS if r.split == "test"]


def _run(capsys: pytest.CaptureFixture[str], *args: str) -> dict:
    cli.main(["benchmark", "--json", *args])
    return json.loads(capsys.readouterr().out)


def _error(capsys: pytest.CaptureFixture[str], *args: str) -> str:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["benchmark", *args])
    assert exit_info.value.code == 2
    return capsys.readouterr().err


def _without_times(report: dict) -> dict:
    for stage in report["stages"].values():
        assert 0 < stage.pop("p50_ms") <= stage.pop("p95_ms")
    return report


def test_recorded_report_is_complete_and_repeatable(capsys: pytest.CaptureFixture[str]) -> None:
    first = _without_times(_run(capsys))
    assert first == _without_times(_run(capsys))
    assert (first["titles"], first["families"]) == (280, 140)
    assert first["niches"] == sorted([*IDS, UNCATEGORIZED])
    assert list(first["stages"]) == ["rules", "ml", "llm"]
    truth = {n: sum(r.label == n for r in TEST) for n in first["niches"]}
    for stage in first["stages"].values():
        scores = stage["scores"]
        rows = dict(zip(scores["labels"], scores["matrix"], strict=True))
        assert {n: sum(rows[n]) for n in truth} == truth
        assert set(scores["labels"]) - set(truth) <= {benchmark.INVALID}
        assert set(scores) == {"labels", "matrix", "classes"}  # one macro F1, over the 28 Niches
        low, high = stage["macro_f1_ci95"]
        assert 0 <= low <= stage["macro_f1"] <= high <= 1
        assert Decimal(stage["cost_per_thousand_usd"]) == 0
    assert first["stages"]["rules"]["macro_f1"] == pytest.approx(0.8199, abs=5e-5)
    assert first["stages"]["ml"]["macro_f1"] >= 0.65
    recorded = first["stages"]["llm"]
    invalid = sum(recorded["failures"].values())
    column = recorded["scores"]["labels"].index(benchmark.INVALID)
    assert sum(row[column] for row in recorded["scores"]["matrix"]) == invalid
    assert first["llm_origin"]["tag"] == "llama3.2:latest"


def test_published_tables_match_the_recording(tmp_path: Path) -> None:
    text = DOCUMENT.read_text(encoding="utf-8")
    copy = tmp_path / "report.md"
    copy.write_text(text, encoding="utf-8")
    cli.main(["benchmark", "--update-doc", str(copy)])

    def cut(document: str) -> str:
        before, rest = document.split("<!-- benchmark:latency:start -->")
        return before + rest.split("<!-- benchmark:latency:end -->")[1]

    assert cut(copy.read_text(encoding="utf-8")) == cut(text)
    published = text.split("<!-- benchmark:latency:start -->")[1]
    assert published.count("| 2026-") == 3


def test_recording_covers_exactly_the_test_titles() -> None:
    origin, answers = llm.read_recording(RECORDED, TEST, IDS)
    assert [a.id for a in answers] == [r.id for r in TEST]
    assert len(answers) == 280
    assert origin.request.niches == IDS
    header = RECORDED.read_text(encoding="utf-8").splitlines()[0]
    assert "/Users/" not in header


def _edit(tmp_path: Path, change: Callable[[list[dict]], object]) -> Path:
    lines = [json.loads(line) for line in RECORDED.read_text(encoding="utf-8").splitlines()]
    change(lines)
    path = tmp_path / "recorded.jsonl"
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda x: x.pop(5), "1 missing ids, such as"),
        (lambda x: x.append(x[-1]), "1 repeated ids"),
        (lambda x: x.append({**x[-1], "id": "alien"}), "1 extra ids, such as ['alien']"),
        (lambda x: x[3].update(text_sha256="0"), "changed, record it again"),
        (lambda x: x[3].update(niche="alien", failure=None), "unknown niche 'alien'"),
        (lambda x: x[3].update(niche="audio", failure="timeout"), ":4: line: Value error"),
        (lambda x: x[3].update(latency_ms="1"), ":4: latency_ms:"),
        (lambda x: x[0].pop("tag"), ":1: tag: Field required"),
        (lambda x: x[0]["request"]["niches"].pop(), "recorded with other niches"),
        (lambda x: x.clear(), "empty recording"),
    ],
)
def test_recording_that_does_not_fit(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    change: Callable[[list[dict]], object],
    message: str,
) -> None:
    path = _edit(tmp_path, change)
    assert message in _error(capsys, "--recorded", str(path))


def test_changed_title_is_named(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    text = DATA.read_text(encoding="utf-8")
    title = json.dumps(TEST[7].text, ensure_ascii=False)
    assert text.count(title) == 1
    data = tmp_path / "offers.jsonl"
    data.write_text(text.replace(title, '"outro produto"'), encoding="utf-8")
    assert f"the title of '{TEST[7].id}' changed" in _error(capsys, "--data", str(data))


def test_labels_and_configuration_share_one_niche_list(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    lines = DATA.read_text(encoding="utf-8").splitlines(keepends=True)
    data = tmp_path / "offers.jsonl"
    data.write_text("".join(x for x in lines if '"niche": "audio"' not in x), encoding="utf-8")
    assert "same niches: ['audio']" in _error(capsys, "--data", str(data), "--llm", "off")


def test_off_mode_and_prices(capsys: pytest.CaptureFixture[str]) -> None:
    report = _run(capsys, "--llm", "off")
    assert list(report["stages"]) == ["rules", "ml"]
    assert report["llm_origin"] is None
    priced = _run(capsys, "--price-input", "0.15", "--price-output", "0.60")
    stage = priced["stages"]["llm"]
    cost = Decimal(stage["mean_input_tokens"]) * Decimal("0.15")
    cost += Decimal(stage["mean_output_tokens"]) * Decimal("0.60")
    assert Decimal(stage["cost_per_thousand_usd"]) == pytest.approx(cost / 1000)
    assert priced["stages"]["ml"]["cost_per_thousand_usd"] == "0"


@pytest.mark.parametrize("price", ["-1", "NaN", "cheap"])
def test_bad_price(capsys: pytest.CaptureFixture[str], price: str) -> None:
    assert "--price-input" in _error(capsys, f"--price-input={price}")


def test_document_without_markers(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "report.md"
    path.write_text("prose", encoding="utf-8")
    assert "expected one <!-- benchmark" in _error(
        capsys, "--llm", "off", "--update-doc", str(path)
    )
    assert path.read_text(encoding="utf-8") == "prose"


@pytest.mark.parametrize("name", ["results", "latency"])
def test_document_with_reversed_markers(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    start, end = (f"<!-- benchmark:{name}:{edge} -->" for edge in ("start", "end"))
    text = DOCUMENT.read_text(encoding="utf-8")
    text = text.replace(start, "<swap>").replace(end, start).replace("<swap>", end)
    path = tmp_path / "report.md"
    path.write_text(text, encoding="utf-8")
    assert f"expected one {start}" in _error(capsys, "--llm", "off", "--update-doc", str(path))
    assert path.read_text(encoding="utf-8") == text


@pytest.mark.parametrize(
    ("option", "source"), [("--recorded", RECORDED), ("--update-doc", DOCUMENT)]
)
def test_paths_stay_in_the_selected_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], option: str, source: Path
) -> None:
    folder = tmp_path / "selected"
    folder.mkdir()
    outside = tmp_path / source.name
    outside.write_bytes(source.read_bytes())
    link = folder / "link"
    link.symlink_to(outside)
    for bad in (folder, link, folder / "missing"):
        assert "expected a regular" in _error(capsys, option, str(bad))
    assert outside.read_bytes() == source.read_bytes()


def _answer(row: Sample, **changes: object) -> object:
    values = {"niche": None, "failure": None, "confidence": None}
    values |= {"input_tokens": 100, "output_tokens": 10, "latency_ms": 5.0} | changes
    return llm.Answer(id=row.id, text_sha256=llm.text_hash(row.text), **values)


def test_a_failure_is_never_a_hit() -> None:
    rows = [Sample(str(i), "x", UNCATEGORIZED, str(i), "test") for i in range(2)]
    answers = [
        _answer(rows[0]),
        _answer(rows[1], failure="timeout", input_tokens=None, output_tokens=None),
    ]
    stage = benchmark._llm(rows, [UNCATEGORIZED], answers, benchmark.Prices(Decimal(1), Decimal(1)))
    assert stage.macro_recall == 0.5  # the abstention counts, the timeout does not
    assert stage.macro_precision == 1
    assert stage.failures == {"timeout": 1}
    assert stage.titles_without_token_count == 1
    assert stage.mean_input_tokens == 100
    assert stage.cost_per_thousand_usd == Decimal("0.11")


def test_ml_learns_only_from_train(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hiding the test rows from training must not change the model."""
    seen = []
    train = benchmark.model.train
    monkeypatch.setattr(
        benchmark.model, "train", lambda task, rows: seen.append(train(task, rows)) or seen[0]
    )
    benchmark._trained(ROWS)
    vocabulary = seen[0][0].transformer_list[0][1].vocabulary_
    only_train = train("niche", [r for r in ROWS if r.split == "train"])
    assert vocabulary == only_train[0].transformer_list[0][1].vocabulary_


SETTINGS = EnrichmentConfig(enabled=True, model="test-model", timeout_seconds=0.3)
Reply = Callable[[str], HttpResponse]


def _completion(content: object, usage: object = None) -> HttpResponse:
    text = content if isinstance(content, str) else json.dumps(content)
    body = {"choices": [{"message": {"content": text}}], "usage": usage}
    return HttpResponse(200, {}, json.dumps(body).encode(), "http://127.0.0.1/")


class _Provider:
    """A scripted HttpClient that records the titles it was asked about."""

    def __init__(self, *replies: object) -> None:
        self._replies = list(replies)
        self.titles: list[str] = []

    async def fetch(self, request: HttpRequest) -> HttpResponse:
        facts = json.loads(json.loads(request.body or b"")["messages"][1]["content"])
        assert (facts["store"], facts["price"]) == ("Loja Exemplo", "R$ 99,90")
        self.titles.append(facts["title"])
        reply = self._replies.pop(0)
        if reply == "timeout":
            await asyncio.sleep(SETTINGS.timeout_seconds)
            raise TransportError("request timed out", url=request.url)
        if isinstance(reply, Exception):
            raise reply
        assert isinstance(reply, HttpResponse)
        return reply


async def _no_sleep(_: float) -> None:
    return None


async def _collect(rows: list[Sample], provider: _Provider) -> list:
    replies = llm.ask(rows, SETTINGS, IDS, provider, sleep=_no_sleep)
    return [answer async for answer in replies]


GOOD = {"niche": "audio", "confidence": 0.9, "summary": None}
USAGE = {"prompt_tokens": 7, "completion_tokens": 3}


def test_live_answers_keep_the_kind_of_failure() -> None:
    replies = [
        (_completion(GOOD, USAGE), "audio", None, 7),
        (_completion({**GOOD, "niche": None}, USAGE), None, None, 7),
        (_completion({**GOOD, "niche": "alien"}, USAGE), None, "unknown_niche", 7),
        (_completion("not json", USAGE), None, "invalid_response", 7),
        (
            _completion({**GOOD, "confidence": 9}, {"prompt_tokens": -1}),
            None,
            "invalid_response",
            None,
        ),
        (HttpResponse(403, {}, b"no", "http://127.0.0.1/"), None, "refused", None),
        ("timeout", None, "timeout", None),
    ]
    provider = _Provider(_completion("warm-up"), *(r[0] for r in replies))
    rows = TEST[: len(replies)]
    answers = asyncio.run(_collect(rows, provider))
    assert [(a.niche, a.failure, a.input_tokens) for a in answers] == [r[1:] for r in replies]
    assert provider.titles == [r.text for r in [rows[0], *rows]]
    assert [a.id for a in answers] == [r.id for r in rows]
    assert answers[0].confidence == 0.9
    assert answers[-1].latency_ms >= 300


@pytest.mark.parametrize(
    "error",
    [
        RateLimitExhaustedError("limit", url="x", retry_after_seconds=1),
        TransportError("connection refused", url="x"),
    ],
)
def test_provider_trouble_stops_the_run(error: Exception) -> None:
    provider = _Provider(_completion(GOOD), error, _completion(GOOD))
    with pytest.raises(ValueError, match="live run stopped at") as raised:
        asyncio.run(_collect(TEST[:2], provider))
    assert isinstance(raised.value.__cause__, EnrichmentError)
    assert len(provider.titles) == 2


def test_real_gateway_waits_outside_the_measured_time() -> None:
    async def scenario() -> list:
        async def chat(request: web.Request) -> web.Response:
            return web.json_response(json.loads(_completion(GOOD, USAGE).body))

        app = web.Application()
        app.router.add_post("/v1/chat/completions", chat)
        async with TestServer(app) as server:
            settings = EnrichmentConfig(base_url=str(server.make_url("/v1")), model="test-model")
            async with llm.open_gateway(settings) as gateway:
                return [a async for a in llm.ask(TEST[:1], settings, IDS, gateway)]

    [answer] = asyncio.run(scenario())
    assert answer.niche == "audio"
    assert answer.latency_ms < 900  # the gateway spaces requests by one second


@pytest.fixture
def enrichment(tmp_path: Path) -> Path:
    (tmp_path / "enrichment.toml").write_text('enabled = true\nmodel = "test-model"\n')
    return tmp_path


ORIGIN = ["--model-name", "Test", "--digest", "0", "--quantization", "none", "--machine", "test"]


def _serve(monkeypatch: pytest.MonkeyPatch, provider: _Provider) -> None:
    def gateway(settings: EnrichmentConfig) -> AbstractAsyncContextManager[_Provider]:
        return nullcontext(provider)

    monkeypatch.setattr(llm, "open_gateway", gateway)
    monkeypatch.setattr(llm, "PACE_SECONDS", 0)


@pytest.mark.parametrize("record", [True, False])
def test_live_command(
    enrichment: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    record: bool,
) -> None:
    _serve(monkeypatch, _Provider(*[_completion(GOOD, USAGE)] * 281))
    path = enrichment / "new.jsonl"
    extra = ["--record", str(path), *ORIGIN] if record else []
    report = _run(capsys, "--llm", "live", "--enrichment", str(enrichment), *extra)
    assert report["llm_origin"]["model"] == ("Test" if record else "not stated")
    assert report["stages"]["llm"]["macro_recall"] == pytest.approx(1 / 28)
    assert path.exists() == record
    if record:
        again = _run(capsys, "--recorded", str(path))
        assert again["stages"]["llm"] == report["stages"]["llm"]


def test_interrupted_run_keeps_the_former_recording(
    enrichment: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    down = TransportError("connection refused", url="x")
    _serve(monkeypatch, _Provider(*[_completion(GOOD, USAGE)] * 2, down))
    path = enrichment / "old.jsonl"
    path.write_text("old")
    args = ["--llm", "live", "--enrichment", str(enrichment), "--record", str(path), *ORIGIN]
    assert "live run stopped at" in _error(capsys, *args)
    assert path.read_text() == "old"
    assert len((enrichment / "old.jsonl.partial").read_text().splitlines()) == 2


def test_live_needs_an_enabled_provider_and_an_origin(
    enrichment: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    live = ["--llm", "live"]
    assert "--llm live needs --enrichment" in _error(capsys, *live)
    record = ["--record", str(enrichment / "x")]
    assert "--record needs" in _error(capsys, *live, "--enrichment", str(enrichment), *record)
    assert "--record only works with --llm live" in _error(capsys, *record)
    (enrichment / "enrichment.toml").write_text("enabled = false")
    assert "enabled = true" in _error(capsys, *live, "--enrichment", str(enrichment))


def test_namespace_defaults_are_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """The command CI runs never opens a gateway."""

    def refuse(settings: EnrichmentConfig) -> None:
        raise AssertionError("offline modes must not call a provider")

    monkeypatch.setattr(llm, "open_gateway", refuse)
    args = Namespace(
        llm="recorded",
        record=None,
        config=Path("config/examples"),
        price_input=Decimal(0),
        price_output=Decimal(0),
    )
    assert benchmark.run(args, ROWS, RECORDED).llm_origin is not None
