"""Unit tests for constrained watch message templates (ADR 0077, issue #204)."""

from __future__ import annotations

import pytest

from uirasu.domain.watch_template import (
    MAX_RENDERED_LENGTH,
    MAX_TEMPLATE_LENGTH,
    MAX_TEMPLATE_LINES,
    MAX_VALUE_LENGTH,
    TEMPLATE_FIELDS,
    TemplateError,
    WatchTemplate,
)

pytestmark = pytest.mark.unit

VALUES = {
    "product": "Tênis Nike Air Force 1",
    "price": "R$ 369,00",
    "store": "Amazon",
    "ceiling": "R$ 450,00",
}


class TestValidTemplates:
    def test_fills_every_allowed_field(self) -> None:
        template = WatchTemplate("{product} por {price} na {store} (teto {ceiling})")
        assert template.render(VALUES) == (
            "Tênis Nike Air Force 1 por R$ 369,00 na Amazon (teto R$ 450,00)"
        )
        assert template.fields == frozenset(TEMPLATE_FIELDS)

    def test_plain_text_without_fields(self) -> None:
        template = WatchTemplate("Achei!")
        assert template.render(VALUES) == "Achei!"
        assert template.fields == frozenset()

    def test_doubled_braces_are_literal(self) -> None:
        assert WatchTemplate("{{price}} = {price}").render(VALUES) == "{price} = R$ 369,00"
        assert WatchTemplate("{{{price}}}").render(VALUES) == "{R$ 369,00}"

    def test_an_expression_inside_doubled_braces_is_only_text(self) -> None:
        assert WatchTemplate("{{ 7*7 }}").render(VALUES) == "{ 7*7 }"

    def test_keeps_up_to_the_line_limit_and_normalizes_crlf(self) -> None:
        text = "\r\n".join(f"linha {i}" for i in range(MAX_TEMPLATE_LINES))
        template = WatchTemplate(text)
        assert template.text.count("\n") == MAX_TEMPLATE_LINES - 1
        assert "\r" not in template.render(VALUES)

    def test_accepts_the_maximum_length(self) -> None:
        WatchTemplate("a" * MAX_TEMPLATE_LENGTH)

    def test_accepts_emoji_sequences(self) -> None:
        text = "🔥 {product} 👨\u200d👩\u200d👧"
        assert WatchTemplate(text).render(VALUES).startswith("🔥 Tênis")


class TestRefusedTemplates:
    @pytest.mark.parametrize("text", ["", "   ", "\n\n"])
    def test_blank(self, text: str) -> None:
        with pytest.raises(TemplateError, match="needs some text"):
            WatchTemplate(text)

    def test_not_text(self) -> None:
        with pytest.raises(TemplateError, match="needs some text"):
            WatchTemplate(42)  # type: ignore[arg-type]

    def test_too_long(self) -> None:
        with pytest.raises(TemplateError, match=f"at most {MAX_TEMPLATE_LENGTH} characters"):
            WatchTemplate("a" * (MAX_TEMPLATE_LENGTH + 1))

    def test_too_many_lines(self) -> None:
        with pytest.raises(TemplateError, match=f"at most {MAX_TEMPLATE_LINES} lines"):
            WatchTemplate("\n".join("x" * (MAX_TEMPLATE_LINES + 1)))

    @pytest.mark.parametrize("char", ["\x00", "\x1b", "\t", "\u202e", "\u200b", "\ufeff"])
    def test_control_and_invisible_characters(self, char: str) -> None:
        with pytest.raises(TemplateError, match="control or invisible"):
            WatchTemplate(f"oi{char}{{price}}")

    @pytest.mark.parametrize("name", ["title", "url", "link", "affiliate", "coupon", "rule"])
    def test_unknown_fields(self, name: str) -> None:
        with pytest.raises(TemplateError, match=f"unknown field {{{name}}}; allowed: {{product}}"):
            WatchTemplate(f"{{{name}}}")

    @pytest.mark.parametrize(
        "name",
        ["chat_id", "destination", "destinations", "channel", "group", "contact", "owner", "user"],
    )
    def test_fields_that_would_choose_a_recipient(self, name: str) -> None:
        with pytest.raises(TemplateError, match="cannot choose a recipient"):
            WatchTemplate(f"{{price}} {{{name}}}")

    @pytest.mark.parametrize(
        "text",
        [
            "{price.__class__}",
            "{price.__class__.__mro__}",
            "{product[0]}",
            "{0}",
            "{}",
            "{price!r}",
            "{price:>10}",
            "{price:{ceiling}}",
            "{ price }",
            "{Price}",
            "{__import__('os')}",
            "{pri{ce}",
            "${price}{7*7}",
        ],
    )
    def test_expressions_formats_and_odd_names(self, text: str) -> None:
        with pytest.raises(TemplateError, match="is not allowed"):
            WatchTemplate(text)

    @pytest.mark.parametrize(
        ("text", "message"),
        [("{price", "never closed"), ("price}", "must close a field"), ("{{price}", "must close")],
    )
    def test_unbalanced_braces(self, text: str, message: str) -> None:
        with pytest.raises(TemplateError, match=message):
            WatchTemplate(text)

    def test_template_error_is_a_value_error(self) -> None:
        assert issubclass(TemplateError, ValueError)


class TestRendering:
    def test_values_are_data_and_never_parsed_again(self) -> None:
        template = WatchTemplate("{product} | {price}")
        values = {**VALUES, "product": "{price} {chat_id} {{x}} <b>x</b> *y* [z](https://e.x)"}
        assert template.render(values) == (
            "{price} {chat_id} {{x}} <b>x</b> *y* [z](https://e.x) | R$ 369,00"
        )

    def test_markup_in_the_template_is_plain_text(self) -> None:
        assert WatchTemplate("<b>{price}</b> *off*").render(VALUES) == "<b>R$ 369,00</b> *off*"

    def test_missing_values_leave_no_double_spaces_or_blank_lines(self) -> None:
        template = WatchTemplate("{product} na {store}\n{store}\nTeto: {ceiling}  ok")
        rendered = template.render({"product": "X", "price": "R$ 1,00"})
        assert rendered == "X na\nTeto: ok"

    def test_blank_values_count_as_missing(self) -> None:
        assert WatchTemplate("[{store}]").render({**VALUES, "store": "   "}) == "[]"

    def test_nothing_left_is_empty(self) -> None:
        assert WatchTemplate("{store}\n{ceiling}").render({"store": None}) == ""

    def test_long_values_are_cut(self) -> None:
        rendered = WatchTemplate("{product}").render({"product": "a" * 500})
        assert len(rendered) == MAX_VALUE_LENGTH
        assert rendered.endswith("…")

    def test_the_whole_result_is_cut(self) -> None:
        template = WatchTemplate("{product} {product} {product} {product}")
        rendered = template.render({"product": "b" * 500})
        assert len(rendered) == MAX_RENDERED_LENGTH
        assert rendered.endswith("…")

    def test_control_characters_and_newlines_in_values_become_spaces(self) -> None:
        values = {**VALUES, "product": "Linha\n1\x00\u202eRLO\ttab"}
        assert WatchTemplate("[{product}]").render(values) == "[Linha 1 RLO tab]"

    def test_unknown_values_are_a_programming_error(self) -> None:
        with pytest.raises(ValueError, match="unknown template values: chat_id"):
            WatchTemplate("{price}").render({**VALUES, "chat_id": "1"})

    def test_values_must_be_text(self) -> None:
        with pytest.raises(TypeError, match="text or None"):
            WatchTemplate("{price}").render({"price": 369})  # type: ignore[dict-item]
        with pytest.raises(TypeError, match="mapping"):
            WatchTemplate("{price}").render(["price"])  # type: ignore[arg-type]
