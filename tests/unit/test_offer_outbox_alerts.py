"""What the operator is told when an Offer Outbox write is skipped (issue #252, ADR 0108)."""

from __future__ import annotations

import asyncio
import errno
import io
import json
import logging
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from uirasu.adapters import offer_outbox_publisher as outbox_module
from uirasu.adapters.offer_outbox_publisher import (
    ALERT_COOLDOWN,
    OfferOutboxDamagedError,
    OfferOutboxPublisher,
    offer_outbox_publisher,
)
from uirasu.app.log import configure
from uirasu.domain.routing import AlertKind, Destination, DestinationKind
from uirasu.ports.ops_alerts import AlertSeverity, OpsAlert
from uirasu.ports.publisher import (
    AlertMessage,
    DeliverySkippedError,
    MessageRejectedError,
    PublicationNotFoundError,
)

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
TITLE = "Invented Cooler 240mm"
LINK = "https://shop.example/invented-cooler"
MESSAGE = AlertMessage(kind=AlertKind.PROMOTION, title=TITLE, price="R$ 199,90", link=LINK)
CUT = b'{"schema_version":"1.0.0","publica'


class Alerts:
    def __init__(self, answer: bool | Exception = True) -> None:
        self.sent: list[OpsAlert] = []
        self.answer = answer

    async def send(self, alert: OpsAlert) -> bool:
        self.sent.append(alert)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class Clock:
    now = T0

    def __call__(self) -> datetime:
        return self.now


class Outbox:
    """A Publisher on one absolute file, with everything the tests turn."""

    def __init__(self, folder: Path) -> None:
        self.path = folder / "private-folder" / "offers.jsonl"
        self.alerts, self.clock = Alerts(), Clock()
        self.publisher = OfferOutboxPublisher(clock=self.clock, alerts=self.alerts)
        self.destination = self.to(self.path)

    @staticmethod
    def to(path: Path) -> Destination:
        return Destination("video-outbox", DestinationKind.THIRD_PARTY, "offer_outbox", str(path))

    def publish(self, path: Path | None = None) -> str:
        destination = self.destination if path is None else self.to(path)
        return asyncio.run(self.publisher.publish(destination, MESSAGE))

    def edit(self, publication_id: str) -> None:
        asyncio.run(self.publisher.edit(publication_id, MESSAGE))

    def skip(self, path: Path | None = None) -> DeliverySkippedError:
        with pytest.raises(DeliverySkippedError) as caught:
            self.publish(path)
        return caught.value

    def cut(self, path: Path | None = None) -> None:
        path = self.path if path is None else path
        path.parent.mkdir(exist_ok=True)
        with path.open("ab") as file:
            file.write(CUT)

    def repair(self) -> None:
        self.path.write_bytes(self.path.read_bytes().removesuffix(CUT))


@pytest.fixture
def outbox(tmp_path: Path) -> Outbox:
    return Outbox(tmp_path)


@pytest.fixture
def logs() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    configure(logging.INFO, stream)
    yield stream
    logging.getLogger().handlers.clear()


def test_the_skip_is_a_rejection_the_engine_already_isolates() -> None:
    error = DeliverySkippedError("video-outbox", "the disk is full")
    assert isinstance(error, MessageRejectedError)
    assert (error.destination_id, error.reason) == ("video-outbox", "the disk is full")
    assert str(error) == "destination 'video-outbox' skipped this delivery: the disk is full"


def test_a_cut_line_is_skipped_with_its_cause_and_one_alert(outbox: Outbox) -> None:
    outbox.cut()
    error = outbox.skip()
    assert error.destination_id == "video-outbox"
    assert error.reason == "offers.jsonl ends in an incomplete line"
    assert isinstance(error.__cause__, OfferOutboxDamagedError)
    (alert,) = outbox.alerts.sent
    assert (alert.severity, alert.component) == (AlertSeverity.WARNING, "offer_outbox")
    assert alert.title == "Offer Outbox: gravação pulada em offers.jsonl"
    assert "última linha do arquivo está incompleta" in alert.body
    assert "Os canais continuam recebendo normalmente" in alert.body
    assert "Gravações puladas desde o último aviso: 1." in alert.body
    assert "apague à mão a última linha, a incompleta" in alert.body


@pytest.mark.parametrize(
    ("error", "words", "advice"),
    [
        (OSError(errno.ENOSPC, "No space left on device"), "disco está cheio", "libere espaço"),
        (PermissionError(errno.EACCES, "denied"), "sem permissão", "permissão de escrita"),
        (OSError(errno.EROFS, "read-only"), "sem permissão", "permissão de escrita"),
        (FileNotFoundError(errno.ENOENT, "gone"), "não foi encontrado", "disco está conectado"),
        (TimeoutError("slow share"), "erro de disco (TimeoutError)", "confira o disco"),
        (ConnectionError("lost share"), "erro de disco (ConnectionError)", "confira o disco"),
    ],
)
@pytest.mark.parametrize("operation", ["publish", "edit"])
def test_a_disk_error_is_skipped_and_told_in_plain_words(
    outbox: Outbox,
    monkeypatch: pytest.MonkeyPatch,
    error: OSError,
    words: str,
    advice: str,
    operation: str,
) -> None:
    publication_id = outbox.publish()

    def fail(path: Path, line: dict[str, object]) -> None:
        raise error

    monkeypatch.setattr(outbox_module, "_append", fail)
    with pytest.raises(DeliverySkippedError) as caught:
        outbox.publish() if operation == "publish" else outbox.edit(publication_id)
    cause = caught.value.__cause__  # Python 3.11 rebuilds a TimeoutError that leaves a thread
    assert type(cause) is type(error)
    assert cause.args == error.args
    assert not isinstance(caught.value, OSError)  # the RetryPolicy would retry it
    assert type(error).__name__ in caught.value.reason
    (alert,) = outbox.alerts.sent
    assert words in alert.body
    assert advice in alert.body


def test_a_real_file_in_place_of_the_folder_is_skipped(outbox: Outbox, tmp_path: Path) -> None:
    (tmp_path / "private-folder").write_text("a file, not a folder")
    assert isinstance(outbox.skip().__cause__, OSError)


@pytest.mark.parametrize(
    "broken",
    [
        b'{"publication_id":"ID","revision":\n',
        b'"ID"\n',
        b'{"publication_id":"ID","revision":"2","destination_id":"d"}\n',
        b'{"publication_id":"ID","revision":2}\n',
        b"\xff\xfe\n",
    ],
    ids=["invalid-json", "not-an-object", "revision-as-text", "no-destination", "invalid-utf-8"],
)
def test_an_unreadable_line_found_by_an_edit_is_damage(outbox: Outbox, broken: bytes) -> None:
    publication_id = outbox.publish()
    line_id = publication_id.rpartition("#")[2]
    with outbox.path.open("ab") as file:
        file.write(broken.replace(b"ID", line_id.encode()))
    before = outbox.path.read_bytes()
    with pytest.raises(DeliverySkippedError) as caught:
        outbox.edit(publication_id)
    assert isinstance(caught.value.__cause__, OfferOutboxDamagedError)
    assert caught.value.reason == "offers.jsonl holds an unreadable line"
    assert outbox.path.read_bytes() == before
    (alert,) = outbox.alerts.sent
    assert "uma linha do arquivo está ilegível" in alert.body
    assert "corrija ou apague à mão a linha ilegível" in alert.body


def test_an_edit_of_a_line_that_left_the_file_is_a_skip_and_still_not_found(
    outbox: Outbox,
) -> None:
    publication_id = outbox.publish()
    outbox.path.write_text("")
    with pytest.raises(PublicationNotFoundError) as caught:
        outbox.edit(publication_id)
    assert isinstance(caught.value, DeliverySkippedError)  # the engine goes on
    assert caught.value.publication_id == publication_id
    assert caught.value.reason == "the publication is no longer in offers.jsonl"
    assert str(caught.value).endswith("skipped this delivery: " + caught.value.reason)
    assert outbox.path.read_text() == ""
    (alert,) = outbox.alerts.sent
    assert "a linha que seria atualizada não está mais no arquivo" in alert.body


def test_an_id_that_never_came_from_an_outbox_is_not_a_skip(outbox: Outbox) -> None:
    with pytest.raises(PublicationNotFoundError) as caught:
        outbox.edit("never-published")
    assert not isinstance(caught.value, DeliverySkippedError)
    assert outbox.alerts.sent == []


def test_a_configuration_error_is_not_a_skip(outbox: Outbox) -> None:
    with pytest.raises(ValueError, match="shorter path"):
        outbox.publish(Path("o" * 200))
    assert outbox.alerts.sent == []


def test_one_alert_per_file_per_hour_with_the_count(outbox: Outbox) -> None:
    outbox.cut()
    for _ in range(3):
        outbox.skip()
    outbox.clock.now = T0 + ALERT_COOLDOWN - timedelta(seconds=1)
    outbox.skip()
    assert len(outbox.alerts.sent) == 1
    outbox.clock.now = T0 + ALERT_COOLDOWN
    outbox.skip()
    assert timedelta(minutes=60) == ALERT_COOLDOWN
    assert len(outbox.alerts.sent) == 2
    assert "último aviso: 4." in outbox.alerts.sent[1].body


def test_each_file_has_its_own_hour(outbox: Outbox, tmp_path: Path) -> None:
    other = tmp_path / "other.jsonl"
    outbox.cut()
    outbox.cut(other)
    outbox.skip()
    outbox.skip(other)
    assert [alert.title.split()[-1] for alert in outbox.alerts.sent] == [
        "offers.jsonl",
        "other.jsonl",
    ]


@pytest.mark.parametrize("operation", ["publish", "edit"])
def test_a_successful_write_ends_the_hour_and_keeps_the_count(
    outbox: Outbox, operation: str
) -> None:
    publication_id = outbox.publish()
    outbox.cut()
    outbox.skip()
    outbox.skip()
    outbox.repair()
    outbox.publish() if operation == "publish" else outbox.edit(publication_id)
    outbox.cut()
    outbox.skip()
    assert len(outbox.alerts.sent) == 2
    assert "último aviso: 2." in outbox.alerts.sent[1].body  # the untold one and this one


@pytest.mark.parametrize("answer", [False, RuntimeError("alert channel down")])
def test_a_failing_alert_port_never_breaks_delivery(
    outbox: Outbox, answer: bool | Exception, logs: io.StringIO
) -> None:
    outbox.alerts.answer = answer
    outbox.cut()
    outbox.skip()
    outbox.skip()
    assert len(outbox.alerts.sent) == 1  # a dead port is not called for every Offer
    outbox.clock.now = T0 + ALERT_COOLDOWN
    outbox.skip()
    assert "último aviso: 3." in outbox.alerts.sent[1].body  # nobody was told of the first two
    assert "offer outbox alert not delivered" in logs.getvalue()


def test_an_alert_port_that_hangs_is_given_up(
    outbox: Outbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Hanging:
        async def send(self, alert: OpsAlert) -> bool:
            await asyncio.Event().wait()
            return True

    monkeypatch.setattr(outbox_module, "_ALERT_TIMEOUT_SECONDS", 0.01)
    outbox.publisher.alerts = Hanging()
    outbox.cut()

    async def bounded() -> None:
        await asyncio.wait_for(outbox.publisher.publish(outbox.destination, MESSAGE), 5)

    with pytest.raises(DeliverySkippedError):
        asyncio.run(bounded())
    outbox.publisher.alerts = outbox.alerts
    outbox.skip()
    assert outbox.alerts.sent == []  # the hour started with the alert that hung
    outbox.clock.now = T0 + ALERT_COOLDOWN
    outbox.skip()
    (alert,) = outbox.alerts.sent
    assert "último aviso: 3." in alert.body  # and its count was given back


@pytest.mark.parametrize("order", [(0, 1), (1, 0)], ids=["first-first", "second-first"])
@pytest.mark.parametrize(
    ("answers", "untold"),
    [((True, True), 0), ((False, True), 1), ((True, False), 2), ((False, False), 3)],
)
def test_overlapping_alerts_count_every_skip_once(
    outbox: Outbox, order: tuple[int, int], answers: tuple[bool, bool], untold: int
) -> None:
    """A write that works while an alert is on its way lets a second alert start."""

    class Slow:
        def __init__(self) -> None:
            self.sent: list[tuple[OpsAlert, asyncio.Future[bool]]] = []
            self.started = asyncio.Event()

        async def send(self, alert: OpsAlert) -> bool:
            answer: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
            self.sent.append((alert, answer))
            self.started.set()
            return await answer

    async def scenario() -> list[str]:
        slow = Slow()
        outbox.publisher.alerts = slow

        async def skipped() -> None:
            with pytest.raises(DeliverySkippedError):
                await outbox.publisher.publish(outbox.destination, MESSAGE)

        async def start() -> asyncio.Task[None]:
            slow.started.clear()
            task = asyncio.create_task(skipped())
            await asyncio.wait_for(slow.started.wait(), 5)
            return task

        outbox.cut()
        first = await start()
        await skipped()  # within the hour: counted, not told
        outbox.repair()
        await outbox.publisher.publish(outbox.destination, MESSAGE)
        outbox.cut()
        tasks = (first, await start())
        for index in order:
            slow.sent[index][1].set_result(answers[index])
            await tasks[index]
        return [alert.body for alert, _ in slow.sent]

    first, second = asyncio.run(scenario())
    assert "último aviso: 1." in first
    assert "último aviso: 2." in second
    outbox.publisher.alerts = outbox.alerts
    outbox.clock.now = T0 + ALERT_COOLDOWN
    outbox.skip()
    assert f"último aviso: {untold + 1}." in outbox.alerts.sent[0].body


def test_a_cancelled_alert_gives_its_count_back(outbox: Outbox) -> None:
    class Cancelled:
        async def send(self, alert: OpsAlert) -> bool:
            raise asyncio.CancelledError

    outbox.publisher.alerts = Cancelled()
    outbox.cut()
    with pytest.raises(asyncio.CancelledError):
        outbox.publish()
    outbox.publisher.alerts = outbox.alerts
    outbox.clock.now = T0 + ALERT_COOLDOWN
    outbox.skip()
    assert "último aviso: 2." in outbox.alerts.sent[0].body


def test_two_spellings_of_one_path_share_the_hour_and_the_count(
    outbox: Outbox, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    outbox.cut()
    (tmp_path / "link").symlink_to(outbox.path.parent, target_is_directory=True)
    spellings = [
        outbox.path,
        Path("private-folder/offers.jsonl"),
        Path("private-folder/../private-folder/offers.jsonl"),
        Path("link/offers.jsonl"),
    ]
    for path in spellings:
        outbox.skip(path)
    assert len(outbox.alerts.sent) == 1
    outbox.clock.now = T0 + ALERT_COOLDOWN
    outbox.skip(spellings[1])
    assert "último aviso: 4." in outbox.alerts.sent[1].body


@pytest.mark.parametrize("error", [OSError("no drive"), RuntimeError("symlink loop")])
def test_a_path_that_cannot_be_resolved_is_still_skipped_with_an_alert(
    outbox: Outbox, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    def unresolvable(self: Path, strict: bool = False) -> Path:
        raise error

    outbox.cut()
    monkeypatch.setattr(Path, "resolve", unresolvable)
    outbox.skip()
    outbox.skip()
    assert len(outbox.alerts.sent) == 1


def test_every_skip_is_logged_even_without_an_alert_port(
    outbox: Outbox, logs: io.StringIO, tmp_path: Path
) -> None:
    outbox.publisher.alerts = None
    outbox.cut()
    outbox.skip()
    outbox.skip()
    text = logs.getvalue()
    entries = [json.loads(line) for line in text.splitlines()]
    assert [entry["message"] for entry in entries] == ["offer outbox write skipped"] * 2
    assert entries[1]["level"] == "warning"
    assert entries[1]["destination"] == "video-outbox"
    assert entries[1]["file"] == "offers.jsonl"
    assert entries[1]["operation"] == "publish"
    assert entries[1]["error_type"] == "OfferOutboxDamagedError"
    assert entries[1]["skipped"] == 2
    assert str(tmp_path) not in text


def test_the_alert_never_carries_the_path_the_title_or_the_link(
    outbox: Outbox, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def full(path: Path, line: dict[str, object]) -> None:
        raise OSError(errno.ENOSPC, "No space left on device", str(path))

    publication_id = outbox.publish()
    monkeypatch.setattr(outbox_module, "_append", full)
    error = outbox.skip()
    outbox.clock.now += ALERT_COOLDOWN
    with pytest.raises(DeliverySkippedError) as edited:
        outbox.edit(publication_id)
    windows = Outbox.to(Path("C:\\private-folder\\offers.jsonl"))
    outbox.publisher = OfferOutboxPublisher(tmp_path, outbox.clock, outbox.alerts)
    with pytest.raises(DeliverySkippedError):
        asyncio.run(outbox.publisher.publish(windows, MESSAGE))
    assert len(outbox.alerts.sent) == 3
    texts = [f"{alert.title}\n{alert.body}" for alert in outbox.alerts.sent]
    for text in (*texts, str(error), str(edited.value)):
        assert "offers.jsonl" in text
        for private in ("private-folder", str(tmp_path), TITLE, LINK, publication_id):
            assert private not in text


def test_the_plugin_takes_its_alert_port_after_loading() -> None:
    publisher = offer_outbox_publisher()
    assert publisher.alerts is None
    alerts = Alerts()
    publisher.alerts = alerts
    assert publisher.alerts is alerts
