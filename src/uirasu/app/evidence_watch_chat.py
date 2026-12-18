"""Connect approved variant previews to the owner-scoped watch chat (#208).

Pass the regular watches, owners and sessions, plus aliases=tuple(...) and
lookup=callable taking WatchCriteria and returning a #208 Snapshot or None.
Keep suggestions=None. Use the #207 in-memory sessions and serialize per owner.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import timedelta

from uirasu.app.watch_chat import WatchChat
from uirasu.app.watch_suggestions import Alias, Preview, Snapshot, suggest
from uirasu.domain.money import format_price
from uirasu.domain.watch import WatchCriteria
from uirasu.domain.watch_evidence import PriceSummary
from uirasu.formatting.watch_chat_texts import PT_BR_CHAT as T
from uirasu.ports.watch_chat import PendingAction, PendingConfirmation, VariantSuggestion

_log = logging.getLogger(__name__)
_DRAFT_ACTIONS = (PendingAction.CREATE, PendingAction.EDIT)
_REASONS = {
    "clarify": "Confira o modelo e a cor para comparar variantes.",
    "insufficient": "Sem alternativas com vantagem comprovada em dias comparáveis.",
    "stale": "Histórico desatualizado. Cadastro manual disponível.",
    "unavailable": "Histórico indisponível. Cadastro manual disponível.",
}


@dataclass(frozen=True, slots=True, kw_only=True)
class _Pending(PendingConfirmation):
    preview: Preview | None
    target: tuple[PendingAction, str | None, int | None]
    preview_token: str


class _InvalidPreviewError(Exception):
    pass


def _version(token: str) -> int:
    # Injective for nonempty #207 tokens. Separate from the SQLite revision.
    return int.from_bytes(b"\x01" + token.encode(), "big")


def _target(pending):
    return pending.action, pending.watch_id, pending.expected_revision


def _stats(summary: PriceSummary) -> str:
    if summary.median is None or summary.minimum is None:
        return "sem preços comparáveis"
    market = summary.variant.market
    return (
        f"mediana {format_price(summary.median, market)}, "
        f"mínimo {format_price(summary.minimum, market)}, "
        f"{summary.sample_count} observações em {summary.covered_days} dias"
    )


def _buttons(preview: Preview) -> tuple[VariantSuggestion, ...]:
    return tuple(
        VariantSuggestion(
            key=f"variant_{i}",
            label=" ".join(option.words),
            evidence=(
                f"{_stats(option.summary)}. Em {option.common_days} dias comuns, "
                f"{option.promotion_days} dias de promoção contra {option.original_days} "
                f"do original. Última em {option.latest:%d/%m/%Y} UTC."
            ),
        )
        for i, option in enumerate(preview.options, 1)
    )


@dataclass(kw_only=True)
class EvidenceWatchChat(WatchChat):
    aliases: tuple[Alias, ...]
    lookup: Callable[[WatchCriteria], Snapshot | None]

    def __post_init__(self):
        if self.suggestions is not None:
            raise ValueError("Use aliases and lookup only")

    def _show_pending(self, owner, pending, *, edit=None):
        if pending.action in _DRAFT_ACTIONS and not isinstance(pending, _Pending):
            draft = self.watches.draft(pending.fields or {})
            try:
                preview = suggest(
                    owner,
                    draft,
                    _version(pending.token),
                    self.aliases,
                    self.lookup(draft.criteria),
                    as_of=self._now(),
                )
                buttons = _buttons(preview)
            except Exception:
                _log.warning("Suggestion lookup failed; manual setup available")
                preview, buttons = None, ()
            pending = _Pending(
                token=pending.token,
                action=pending.action,
                fields=pending.fields,
                watch_id=pending.watch_id,
                expected_revision=pending.expected_revision,
                suggestions=buttons,
                preview=preview,
                target=_target(pending),
                preview_token=pending.token,
            )
        return super()._show_pending(owner, pending, edit=edit)

    def _pending_reply(self, pending, *, edit):
        reply = super()._pending_reply(pending, edit=edit)
        if not isinstance(pending, _Pending):
            return reply
        extra = []
        preview = pending.preview
        if preview and preview.summary:
            s = preview.summary
            extra.append(
                f"Original em {s.window_days} dias ({s.window_start:%d/%m/%Y} a "
                f"{s.window_end:%d/%m/%Y} UTC) — {_stats(s)}."
            )
        if not preview or preview.reason:
            extra.append(_REASONS[preview.reason if preview else "unavailable"])
        chosen = [s.label for s in pending.suggestions if s.key in pending.accepted]
        extra.append(
            "Salvar original OU " + " OU ".join(chosen) if chosen else "Salvar só o original."
        )
        if pending.action is PendingAction.EDIT:
            extra.append(
                "Ao salvar, as alternativas anteriores serão substituídas pela seleção acima."
            )
        return replace(reply, text=reply.text + "\n\n" + "\n".join(extra))

    def _toggle(self, owner, token, index, message_id):
        session = self._session(owner)
        p = session.pending if session else None
        if (
            not isinstance(p, _Pending)
            or p.token != token
            or not p.preview
            or p.preview.owner != owner
            or not 0 <= index < len(p.suggestions)
        ):
            return self._expired()
        # Rotate the confirmation token, retaining the original evidence version.
        updated = replace(
            p, token=self.token_factory(), accepted=p.accepted ^ {p.suggestions[index].key}
        )
        return super()._show_pending(owner, updated, edit=message_id)

    def _confirm(self, owner, token, message_id, *, accept):
        try:
            return super()._confirm(owner, token, message_id, accept=accept)
        except _InvalidPreviewError:
            self._save_session(owner, self._fresh(owner))
            return self._expired()

    def _selection(self, owner, p):
        if not isinstance(p, _Pending) or p.target != _target(p):
            raise _InvalidPreviewError
        if p.preview is None:
            if p.accepted or p.suggestions:
                raise _InvalidPreviewError
            return None
        if p.suggestions != _buttons(p.preview) or not p.accepted <= {s.key for s in p.suggestions}:
            raise _InvalidPreviewError
        if p.accepted:
            summary = p.preview.summary
            if not summary or not timedelta() <= self._now() - summary.window_end < timedelta(
                days=1
            ):
                raise _InvalidPreviewError
        choices = tuple(i for i, s in enumerate(p.suggestions, 1) if s.key in p.accepted)
        try:
            return p.preview.accept(
                owner,
                self.watches.draft(p.fields or {}),
                _version(p.preview_token),
                choices=choices,
            )
        except (TypeError, ValueError) as error:
            raise _InvalidPreviewError from error

    def _apply(self, owner, pending):
        if pending.action not in _DRAFT_ACTIONS:
            return super()._apply(owner, pending)
        selection = self._selection(owner, pending)
        fields = pending.fields or {}
        if pending.action is PendingAction.CREATE:
            watch = self.watches.create(
                owner, fields, request_id=pending.request_id, selection=selection
            )
            return watch.id, T.SAVED
        watch = self.watches.edit(
            owner,
            pending.watch_id,
            fields,
            expected_revision=pending.expected_revision,
            request_id=pending.request_id,
            selection=selection,
        )
        return watch.id, T.EDITED
