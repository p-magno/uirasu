"""Offline round trips and Stage 1 comparison on the same unseen families (ADR 0019)."""

import json
from pathlib import Path

import pytest

from uirasu.config.loader import load_config
from uirasu.ml.data import read_data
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
    assert 0 < report["p50_ms"] <= report["p95_ms"] < 5
    model = ml.train(task, rows)
    truth = [r.label for r in test]
    if task == "niche":
        port: NicheClassifier = ml.TrainedNicheClassifier(path)
        assert isinstance(port, NicheClassifier)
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
    for bad in (folder, link, folder / ".." / target.name):
        with pytest.raises(SystemExit) as err:
            cli.main(["train", "--task", "niche", "--data", str(bad), "--out", "unused.skops"])
        assert err.value.code == 2
        assert "regular dataset file" in capsys.readouterr().err
