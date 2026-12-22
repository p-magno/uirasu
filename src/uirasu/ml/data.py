"""Read labeled Stage 2 samples without importing the optional extra (ADR 0019)."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

SIGNALS = frozenset({"other", "out_of_stock", "sarcasm"})


@dataclass(frozen=True, slots=True)
class Sample:
    id: str
    text: str
    label: str
    group: str
    split: str


def _sample(record: object, task: str) -> Sample:
    text, label = {"niche": ("title", "niche"), "comments": ("text", "signal")}[task]
    fields = {"id", text, label, "group", "split"}
    if not isinstance(record, dict) or set(record) != fields:
        raise ValueError(f"expected fields {sorted(fields)}")
    for key, value in record.items():
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{key} must be a non-empty string")
    if record["split"] not in {"train", "test"}:
        raise ValueError("split must be train or test")
    if task == "comments" and record[label] not in SIGNALS:
        raise ValueError(f"unknown signal {record[label]!r}")
    if task == "niche" and not re.fullmatch("[a-z0-9][a-z0-9_-]{0,63}", record[label]):
        raise ValueError(f"invalid niche id {record[label]!r}")
    return Sample(record["id"], record[text], record[label], record["group"], record["split"])


def read_data(path: Path, task: str) -> list[Sample]:
    """Read UTF-8 JSON Lines with unique ids and disjoint families."""
    ids: set[str] = set()
    groups: dict[str, str] = {}
    rows = []
    with path.open(encoding="utf-8") as source:
        for number, line in enumerate(source, 1):
            try:
                row = _sample(json.loads(line), task)
                if row.id in ids:
                    raise ValueError(f"duplicate id {row.id!r}")
                if groups.setdefault(row.group, row.split) != row.split:
                    raise ValueError(f"group {row.group!r} crosses splits")
            except ValueError as exc:
                raise ValueError(f"{path}:{number}: {exc}") from exc
            ids.add(row.id)
            rows.append(row)
    return rows
