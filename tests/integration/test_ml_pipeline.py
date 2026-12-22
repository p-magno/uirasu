"""Offline round trips and Stage 1 comparison on the same unseen families (ADR 0019)."""

import json
from collections.abc import Callable
from math import ceil
from pathlib import Path
from time import perf_counter_ns, sleep
from zipfile import ZipFile

import pytest

from uirasu.config.loader import load_config
from uirasu.ml.data import Sample, read_data
from uirasu.ml.metrics import metrics
from uirasu.ports.classifier import NicheClassifier

pytest.importorskip("sklearn")
pytest.importorskip("skops.io")
ml = pytest.importorskip("uirasu.ml.model")
cli = pytest.importorskip("uirasu.ml.__main__")
pytestmark = pytest.mark.integration


@pytest.mark.parametrize(
    ("task", "file", "floor"),
    [("niche", "niche_offers", 0.65), ("comments", "comment_signals", 0.56)],
)
def test_pipeline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], task: str, file: str, floor: float
) -> None:
    data = Path(f"data/synthetic/{file}.jsonl")
    path = tmp_path / "model.skops"
    args = ["--task", task, "--data", str(data)]
    cli.main(["train", *args, "--out", str(path)])
    capsys.readouterr()
    cli.main(["evaluate", *args, "--model", str(path), "--json"])
    report = json.loads(capsys.readouterr().out)
    rows = read_data(data, task)
    test = [r for r in rows if r.split == "test"]
    assert report["macro_f1"] >= floor
    assert 0 < report["p50_ms"] <= report["p95_ms"]
    model = ml.train(task, rows)
    truth = [r.label for r in test]
    if task == "niche":
        port: NicheClassifier = ml.TrainedNicheClassifier(path)
        assert isinstance(port, NicheClassifier)
        _assert_fast(rows, lambda title: port.classify(title).niche)
        predicted = [port.classify(r.text).niche for r in test]
        rules = load_config("config/examples").niche_classifier()
        baseline = metrics(truth, [rules.classify(r.text).niche for r in test])
        print("rules", baseline["macro_f1"], "model", report["macro_f1"])
        assert "confidence" in port.classify("tablet").reason
        with pytest.raises(TypeError):
            port.classify(None)
        assert port.classify("").is_uncategorized
        assert port.classify("zzzzqqqqxx").is_uncategorized
        with pytest.raises(ValueError, match="task"):
            ml.TrainedCommentSignalClassifier(path)
    else:
        comments = ml.TrainedCommentSignalClassifier(path)
        predicted = [comments.classify(r.text) for r in test]
        assert comments.classify("") == "other"
    assert predicted == model.predict([r.text for r in test]).tolist()
    assert report["matrix"] == metrics(truth, predicted)["matrix"]


def test_reject_dataset_escape(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = tmp_path / "dataset"
    folder.mkdir()
    target = tmp_path / "outside.jsonl"
    target.write_text("{}")
    link = folder / "link.jsonl"
    link.symlink_to(target)
    for bad in (folder, link):
        with pytest.raises(SystemExit) as err:
            cli.main(["train", "--task", "niche", "--data", str(bad), "--out", "unused.skops"])
        assert err.value.code == 2
        assert "regular dataset file" in capsys.readouterr().err


def _assert_fast(rows: list[Sample], classify: Callable[[str], str]) -> None:
    """The 95th percentile of each title's best time: a busy machine delays random calls."""
    titles = [r.text for r in rows if r.split == "test"]
    best = [float("inf")] * len(titles)
    for _ in range(5):
        for i, title in enumerate(titles):
            start = perf_counter_ns()
            classify(title)
            best[i] = min(best[i], (perf_counter_ns() - start) / 1e6)
    assert sorted(best)[ceil(len(best) * 0.95) - 1] < 5


def test_slow_classifier_fails_budget() -> None:
    def slow(text: str) -> str:
        sleep(0.006)
        return text

    with pytest.raises(AssertionError):
        _assert_fast([Sample("1", "slow", "slow", "g", "test")], slow)


def test_private_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    private = tmp_path / "private"
    private.mkdir()
    path = private / "offers.jsonl"
    path.write_bytes(Path("data/synthetic/niche_offers.jsonl").read_bytes())
    folder = tmp_path / "project"
    folder.mkdir()
    monkeypatch.chdir(folder)
    for data in (path, Path("../private/offers.jsonl")):
        cli.main(["train", "--task", "niche", "--data", str(data), "--out", "test.skops"])
        assert Path("test.skops").is_file()
        Path("test.skops").unlink()


@pytest.mark.parametrize("kind", ["empty", "broken", "[]", "{}", "missing", "unfitted", "svc"])
def test_bad_model(tmp_path: Path, kind: str, capsys: pytest.CaptureFixture[str]) -> None:
    import sklearn
    import skops.io as sio
    from sklearn.base import clone
    from sklearn.svm import LinearSVC

    path = tmp_path / "bad.skops"
    path.touch()
    if kind in ("broken", "[]", "{}"):
        with ZipFile(path, "w") as archive:
            archive.writestr("schema.json", kind)
    elif kind == "missing":
        sio.dump({}, path)
    elif kind in ("unfitted", "svc"):
        rows = [Sample(x, x, x, x, "train") for x in ("tablet", "mouse")]
        model = ml.train("niche", rows)
        if kind == "svc":
            model.steps[-1] = ("svc", LinearSVC())
            model.fit(["tablet", "mouse"], ["tablet", "mouse"])
        else:
            model = clone(model)
        sio.dump(
            dict(
                model=model, task="niche", labels=["mouse", "tablet"], sklearn=sklearn.__version__
            ),
            path,
        )
    with pytest.raises(ml.UnsafeModelError, match="unsupported model file") as error:
        ml.TrainedNicheClassifier(path)
    assert error.value.__cause__ is not None
    with pytest.raises(SystemExit) as exit_info:
        cli.main(
            [
                "evaluate",
                "--task",
                "niche",
                "--data",
                "data/synthetic/niche_offers.jsonl",
                "--model",
                str(path),
            ]
        )
    assert exit_info.value.code != 0
    err = capsys.readouterr().err
    assert "unsupported model file" in err
    assert "Traceback" not in err


def test_boolean_threshold(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="min_confidence"):
        ml.TrainedNicheClassifier(tmp_path, min_confidence=True)
