"""Hand-made defects in the Stage 2 boundary (ADR 0019)."""

import pickle
from pathlib import Path

import pytest

from uirasu.ml.data import Sample
from uirasu.ml.metrics import metrics

pytestmark = pytest.mark.sabotage


def test_true_rows_to_predicted_rows() -> None:
    assert metrics(["a", "a", "b"], ["b", "b", "b"])["matrix"] == [[0, 2], [0, 1]]


@pytest.fixture
def model_module():
    pytest.importorskip("sklearn")
    pytest.importorskip("skops.io")
    from uirasu.ml import model

    return model


def test_allow_list_to_trust_everything(tmp_path: Path, model_module) -> None:
    import skops.io as sio

    path = tmp_path / "fake.skops"
    sio.dump(Sample("id", "text", "x", "g", "train"), path)
    with pytest.raises(model_module.UnsafeModelError, match="Sample"):
        model_module.TrainedNicheClassifier(path)


def test_skops_to_pickle(tmp_path: Path, model_module) -> None:
    marker = tmp_path / "executed"

    class Payload:
        def __reduce__(self):
            return Path.touch, (marker,)

    path = tmp_path / "fake.skops"
    path.write_bytes(pickle.dumps(Payload()))
    with pytest.raises(model_module.UnsafeModelError):
        model_module.TrainedNicheClassifier(path)
    assert not marker.exists()


def test_threshold_to_always_accept_and_test_to_train(tmp_path: Path, model_module) -> None:
    rows = [Sample(x, x, x, x, "train") for x in ["tablet", "mouse"]]
    rows.append(Sample("3", "banana", "secret", "3", "test"))
    pipeline = model_module.train("niche", rows)
    assert "secret" not in pipeline.classes_
    path = tmp_path / "tiny.skops"
    model_module.save(pipeline, "niche", path)
    strict = model_module.TrainedNicheClassifier(path, min_confidence=1)
    raw = strict.predict("tablet")
    assert raw.label == "tablet"
    assert 0.5 < raw.confidence < 1
    assert strict.classify("tablet").is_uncategorized
    report = model_module.evaluate(rows, lambda text: "secret")
    assert report["labels"] == ["secret"]
