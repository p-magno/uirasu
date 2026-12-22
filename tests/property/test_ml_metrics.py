"""Compare the independent scorer with the library reference."""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from uirasu.ml.metrics import metrics

reference = pytest.importorskip("sklearn.metrics")
pytestmark = pytest.mark.property


@settings(deadline=None, max_examples=25)
@given(st.lists(st.tuples(st.sampled_from("abc"), st.sampled_from("abc")), min_size=1))
def test_scores(pairs: list[tuple[str, str]]) -> None:
    truth, predicted = zip(*pairs, strict=True)
    report = metrics(truth, predicted)
    labels = report["labels"]
    assert labels == sorted(set(truth) | set(predicted))
    assert report["matrix"] == reference.confusion_matrix(truth, predicted, labels=labels).tolist()
    expected = reference.classification_report(truth, predicted, output_dict=True, zero_division=0)
    assert report["macro_f1"] == pytest.approx(expected["macro avg"]["f1-score"])
    for label in labels:
        for key in ("precision", "recall", "f1-score"):
            assert report["classes"][label][key] == pytest.approx(expected[label][key])
