"""Property tests for watch message templates (ADR 0077, issue #204)."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.domain.watch_template import (
    MAX_RENDERED_LENGTH,
    TEMPLATE_FIELDS,
    TemplateError,
    WatchTemplate,
)

pytestmark = pytest.mark.property

_VALUE = st.none() | st.text(max_size=300)
_VALUES = st.fixed_dictionaries({name: _VALUE for name in TEMPLATE_FIELDS})


@given(text=st.text(max_size=300), values=_VALUES)
def test_any_text_is_either_refused_or_renders_bounded_plain_text(
    text: str, values: dict[str, str | None]
) -> None:
    try:
        template = WatchTemplate(text)
    except TemplateError:
        return
    rendered = template.render(values)
    assert len(rendered) <= MAX_RENDERED_LENGTH
    assert all(line == line.strip() and line for line in rendered.split("\n") if rendered)
    assert template.fields <= frozenset(TEMPLATE_FIELDS)


@given(value=st.text(alphabet="{}abcdeflmnoprstuchi_ ", max_size=60))
def test_a_value_is_never_expanded_as_a_field(value: str) -> None:
    rendered = WatchTemplate("[{product}]").render(
        {"product": value, "price": "PRICE", "store": "STORE", "ceiling": "CEIL"}
    )
    for marker in ("PRICE", "STORE", "CEIL"):
        assert marker not in rendered
    assert rendered == f"[{' '.join(value.split())}]"


@given(fields=st.lists(st.sampled_from(TEMPLATE_FIELDS), min_size=1, max_size=4))
def test_rendering_is_deterministic(fields: list[str]) -> None:
    template = WatchTemplate(" ".join(f"{{{name}}}" for name in fields))
    values = {name: name.upper() for name in TEMPLATE_FIELDS}
    first = template.render(values)
    again = WatchTemplate(template.text).render(dict(values))
    assert first == again == " ".join(name.upper() for name in fields)
