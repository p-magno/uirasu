"""Evidence-backed variant suggestions inside the watch chat (#208, ADR 0081, ADR 0083).

``EvidenceWatchChat`` is a ``WatchChat`` whose summaries of a new or edited watch carry the
comparison of ``uirasu.app.watch_suggestions``: the original's 45-day price evidence and up to
three variants of the same family with more comparable promotion days. Whoever wires the bot
supplies the curated ``aliases`` and ``lookup`` (criteria -> fresh ``Snapshot`` or ``None``);
the core reads no history of its own here.

- Nothing is added without a tap: each variant is a toggle, and every toggle replaces the
  confirmation token, so an older [Save] can never confirm a different selection.
- The selection is checked again on [Save]: same owner, draft, target watch and evidence version;
  accepted variants also need evidence less than a day old. Anything else answers "expired" and
  saves nothing.
- A failing ``lookup`` leaves manual setup working (the summary says the history is unavailable).
- Saving an edit replaces the watch's earlier alternatives with the selection shown.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import timedelta

from uirasu.app.watch_chat import WatchChat, _Out
from uirasu.app.watch_suggestions import Alias, Preview, Selection, Snapshot, suggest
from uirasu.domain.money import format_price
from uirasu.domain.watch import WatchCriteria
from uirasu.domain.watch_evidence import PriceSummary
from uirasu.formatting.watch_chat_texts import PT_BR_CHAT as T
from uirasu.ports.watch_chat import (
    ChatReply,
    PendingAction,
    PendingConfirmation,
    VariantSuggestion,
)

__all__ = ["EvidenceLookup", "EvidenceWatchChat"]

EvidenceLookup = Callable[[WatchCriteria], Snapshot | None]

_log = logging.getLogger("uirasu.watch_chat.evidence")
_DRAFT_ACTIONS = (PendingAction.CREATE, PendingAction.EDIT)
_FRESH = timedelta(days=1)
_REASONS = {
    "clarify": T.EVIDENCE_CLARIFY,
    "insufficient": T.EVIDENCE_INSUFFICIENT,
    "stale": T.EVIDENCE_STALE,
    "unavailable": T.EVIDENCE_UNAVAILABLE,
}

Target = tuple[PendingAction, str | None, int | None]


@dataclass(frozen=True, slots=True, kw_only=True)
class _Pending(PendingConfirmation):
    """A draft summary with the preview it was shown with.

    ``target`` is what the preview was computed for; ``preview_token`` names the evidence
    version and stays the same while toggles rotate ``token``.
    """

    preview: Preview | None
    target: Target
    preview_token: str


class _InvalidPreviewError(Exception):
    """The selection no longer matches what was shown: save nothing."""


def _version(token: str) -> int:
    """A positive evidence version from a token (injective for non-empty tokens)."""
    return int.from_bytes(b"\x01" + token.encode(), "big")


def _target(pending: PendingConfirmation) -> Target:
    return pending.action, pending.watch_id, pending.expected_revision


def _stats(summary: PriceSummary) -> str:
    if summary.median is None or summary.minimum is None:
        return T.EVIDENCE_NO_PRICES
    market = summary.variant.market
    return T.EVIDENCE_STATS.format(
        median=format_price(summary.median, market),
        minimum=format_price(summary.minimum, market),
        samples=summary.sample_count,
        days=summary.covered_days,
    )


def _buttons(preview: Preview) -> tuple[VariantSuggestion, ...]:
    return tuple(
        VariantSuggestion(
            key=f"variant_{index}",
            label=" ".join(option.words),
            evidence=T.EVIDENCE_OPTION.format(
                stats=_stats(option.summary),
                common=option.common_days,
                promotions=option.promotion_days,
                original=option.original_days,
                latest=f"{option.latest:%d/%m/%Y}",
            ),
        )
        for index, option in enumerate(preview.options, 1)
    )


@dataclass(kw_only=True)
class EvidenceWatchChat(WatchChat):
    """``WatchChat`` with the #208 comparison; keep ``suggestions`` unset."""

    aliases: Sequence[Alias] = field(default=())
    lookup: EvidenceLookup

    def __post_init__(self) -> None:
        if self.suggestions is not None:
            raise ValueError("EvidenceWatchChat takes aliases and lookup, not suggestions.")
        self.aliases = tuple(self.aliases)

    # Not "_preview": WatchChat._preview renders alert-text previews for /mensagem.
    def _evidence_preview(self, owner: str, pending: PendingConfirmation) -> Preview | None:
        draft = self.watches.draft(pending.fields or {})
        try:
            snapshot = self.lookup(draft.criteria)
            return suggest(
                owner, draft, _version(pending.token), self.aliases, snapshot, as_of=self._now()
            )
        except Exception as error:  # a broken history must leave manual setup usable
            _log.warning(
                "watch evidence unavailable; manual setup continues",
                extra={"error_type": type(error).__name__},
            )
            return None

    def _show_pending(
        self, owner: str, pending: PendingConfirmation, *, edit: int | None = None
    ) -> _Out:
        if pending.action in _DRAFT_ACTIONS and not isinstance(pending, _Pending):
            preview = self._evidence_preview(owner, pending)
            pending = _Pending(
                token=pending.token,
                action=pending.action,
                fields=pending.fields,
                watch_id=pending.watch_id,
                expected_revision=pending.expected_revision,
                suggestions=_buttons(preview) if preview is not None else (),
                preview=preview,
                target=_target(pending),
                preview_token=pending.token,
            )
        return super()._show_pending(owner, pending, edit=edit)

    def _pending_reply(self, pending: PendingConfirmation, *, edit: int | None) -> ChatReply:
        reply = super()._pending_reply(pending, edit=edit)
        if not isinstance(pending, _Pending):
            return reply
        extra = []
        preview = pending.preview
        if preview is not None and preview.summary is not None:
            summary = preview.summary
            extra.append(
                T.EVIDENCE_ORIGINAL.format(
                    days=summary.window_days,
                    start=f"{summary.window_start:%d/%m/%Y}",
                    end=f"{summary.window_end:%d/%m/%Y}",
                    stats=_stats(summary),
                )
            )
        if preview is None or preview.reason:
            extra.append(_REASONS[preview.reason if preview else "unavailable"])
        if preview is None and pending.action is PendingAction.EDIT:
            # Without evidence the edit keeps the family (SubscriberWatches.edit): say so.
            extra.append(T.EVIDENCE_KEEPS)
            return replace(reply, text=reply.text + "\n\n" + "\n".join(extra))
        chosen = [s.label for s in pending.suggestions if s.key in pending.accepted]
        extra.append(
            T.EVIDENCE_SAVE_EITHER.format(choices=T.EVIDENCE_OR.join(chosen))
            if chosen
            else T.EVIDENCE_SAVE_ORIGINAL
        )
        if pending.action is PendingAction.EDIT:
            extra.append(T.EVIDENCE_REPLACES)
        return replace(reply, text=reply.text + "\n\n" + "\n".join(extra))

    def _toggle(self, owner: str, token: str, index: int, message_id: int | None) -> _Out:
        session = self._session(owner)
        pending = session.pending if session is not None else None
        if (
            not isinstance(pending, _Pending)
            or pending.token != token
            or pending.preview is None
            or pending.preview.owner != owner
            or not 0 <= index < len(pending.suggestions)
        ):
            return self._expired()
        updated = replace(
            pending,
            token=self.token_factory(),  # an older [Save] cannot confirm the new selection
            accepted=pending.accepted ^ {pending.suggestions[index].key},
        )
        return super()._show_pending(owner, updated, edit=message_id)

    def _confirm(self, owner: str, token: str, message_id: int | None, *, accept: bool) -> _Out:
        try:
            return super()._confirm(owner, token, message_id, accept=accept)
        except _InvalidPreviewError:
            self._save_session(owner, self._fresh(owner))
            return self._expired()

    def _selection(self, owner: str, pending: PendingConfirmation) -> Selection | None:
        if not isinstance(pending, _Pending) or pending.target != _target(pending):
            raise _InvalidPreviewError
        preview = pending.preview
        if preview is None:
            if pending.accepted or pending.suggestions:
                raise _InvalidPreviewError
            return None
        keys = {s.key for s in pending.suggestions}
        if pending.suggestions != _buttons(preview) or not pending.accepted <= keys:
            raise _InvalidPreviewError
        if pending.accepted:
            summary = preview.summary
            if summary is None or not timedelta() <= self._now() - summary.window_end < _FRESH:
                raise _InvalidPreviewError
            # The evidence may have moved on since the summary: every chosen variant must
            # still be suggested now, or the owner confirms something no longer backed.
            current = self._evidence_preview(owner, pending)
            still = {s.key for s in _buttons(current)} if current is not None else set()
            if not pending.accepted <= still:
                raise _InvalidPreviewError
        choices = tuple(
            i for i, s in enumerate(pending.suggestions, 1) if s.key in pending.accepted
        )
        try:
            return preview.accept(
                owner,
                self.watches.draft(pending.fields or {}),
                _version(pending.preview_token),
                choices=choices,
            )
        except (TypeError, ValueError) as error:
            raise _InvalidPreviewError from error

    def _apply(self, owner: str, pending: PendingConfirmation) -> tuple[str | None, str]:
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
            str(pending.watch_id),
            fields,
            expected_revision=int(pending.expected_revision or 0),
            request_id=pending.request_id,
            selection=selection,
        )
        return watch.id, T.EDITED
