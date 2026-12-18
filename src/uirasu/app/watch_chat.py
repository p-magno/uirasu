"""Guided buttons and typed commands for Subscriber Watches (ADR 0080, issue #207).

``WatchChat.handle`` takes one update that a transport adapter validated as coming from a private
chat (``ChatText`` or ``ButtonTap``) and returns the replies for that same chat. Commands and
buttons are two ways into the same ``SubscriberWatches`` operations, always for the owner that the
injected ``OwnerResolver`` gives for the chat:

- **Summary before saving:** creating, editing, changing the alert text and deleting first show a
  summary with [Save] [Cancel]. Pausing and resuming act at once; repeating them changes nothing.
- **Stale actions:** a confirmation button carries a random token that exists only in its owner's
  session, so another owner's token, a replaced summary or a session lost on restart reads as
  expired. Buttons on a watch carry its revision: a watch changed since the message was sent is
  shown again instead of being overwritten.
- **Repeated confirmations:** the store request id comes from the token, and confirmed tokens are
  remembered, so tapping [Save] twice (or two copies racing) saves one watch.
- **Errors:** what a subscriber types never raises; a locked store answers "try again" and
  changes nothing. Only programming errors propagate.
- **Suggestions (#208):** an optional ``WatchSuggestions`` adds opt-in variants to the summary of a
  new watch. Nothing is added without a tap, and a failing provider leaves manual setup working.
"""

from __future__ import annotations

import logging
import re
import secrets
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal

from uirasu.app.subscriber_watches import SubscriberWatches
from uirasu.domain.money import Money, format_price, parse_price
from uirasu.domain.offer import Offer, OfferError, OfferNormalizer, RawOffer
from uirasu.domain.subscriber_watch import (
    MAX_NAME_LENGTH,
    MAX_PHRASE_LENGTH,
    MAX_PHRASES,
    SubscriberWatch,
    SubscriberWatchMatch,
    check_owner,
    check_watch_id,
)
from uirasu.domain.watch import searchable_tokens
from uirasu.domain.watch_template import (
    MAX_TEMPLATE_LENGTH,
    MAX_TEMPLATE_LINES,
    TEMPLATE_FIELDS,
    TemplateError,
    WatchTemplate,
)
from uirasu.formatting.watch_chat_texts import PT_BR_CHAT as T
from uirasu.ports.subscriber_watches import (
    FamilyLimitError,
    UnknownWatchError,
    WatchRequestReusedError,
    WatchRevisionConflictError,
    WatchStoreBusyError,
)
from uirasu.ports.watch_chat import (
    Button,
    ButtonTap,
    ChatReply,
    ChatResponse,
    ChatSession,
    ChatText,
    ChatUpdate,
    OwnerResolver,
    PendingAction,
    PendingConfirmation,
    TapAnswer,
    VariantSuggestion,
    WatchChatSessions,
    WatchStep,
    WatchSuggestions,
)

__all__ = [
    "CALLBACK_PREFIX",
    "DEFAULT_SESSION_TTL",
    "MAX_LISTED",
    "MAX_SUGGESTIONS",
    "ChatInputError",
    "WatchChat",
    "parse_ceiling",
    "parse_quick",
    "parse_words",
]

CALLBACK_PREFIX = "w1"
DEFAULT_SESSION_TTL = timedelta(minutes=30)
MAX_LISTED = 20
MAX_SUGGESTIONS = 3
_MAX_COMPLETED = 10
_MAX_INPUT = 1000
_WORD = re.compile(r"[\"“”]([^\"“”]*)[\"“”]|([^\s,;\"“”]+)")
_COMMAND = re.compile(r"/([A-Za-z_]+)(?:@\w+)?(?:\s+(.*))?\Z", re.DOTALL)
_CLEARS = frozenset({"-", "nenhum", "nenhuma", "sem", "nada"})
_DEFAULT_WORDS = frozenset({"padrao", "padrão", "default"})
_STEP_CODES = {
    "w": WatchStep.WORDS,
    "x": WatchStep.EXCLUDED,
    "c": WatchStep.CEILING,
    "n": WatchStep.NAME,
}
_FIELDS_TEXT = " ".join(f"{{{name}}}" for name in TEMPLATE_FIELDS)
_PREVIEW_PRICE = Decimal("199.90")

_log = logging.getLogger("uirasu.watch_chat")


class SuggestionsUnavailableError(Exception):
    """The suggestion provider failed while applying the variants the owner confirmed."""


def _is_number(text: str) -> bool:
    """ASCII digits only: ``str.isdigit`` also accepts ``²``, which ``int`` refuses."""
    return text.isascii() and text.isdigit()


class ChatInputError(ValueError):
    """Subscriber text that cannot be used; the message is ready to show (pt-BR)."""


def _fold(text: str) -> str:
    return text.strip().casefold()


def parse_words(text: str) -> list[str]:
    """Words and quoted phrases: ``tênis "air force" branco`` → ``["tênis", "air force", ...]``.

    Every entry must appear in an Offer title for the watch to match. Commas also separate.
    """
    items = [(quoted or bare).strip() for quoted, bare in _WORD.findall(text)]
    items = [item for item in items if item]
    if not items or not all(searchable_tokens(item) for item in items):
        raise ChatInputError(T.BAD_WORDS)
    if len(items) > MAX_PHRASES:
        raise ChatInputError(T.TOO_MANY.format(limit=MAX_PHRASES))
    if any(len(item) > MAX_PHRASE_LENGTH for item in items):
        raise ChatInputError(T.TOO_LONG.format(limit=MAX_PHRASE_LENGTH))
    return items


def _parse_excluded(text: str) -> list[str]:
    return [] if _fold(text) in _CLEARS else parse_words(text)


def parse_ceiling(text: str, chat: WatchChat) -> str | None:
    """A price ceiling in the market format (``450``, ``R$ 1.299,90``); ``-`` clears it."""
    if _fold(text) in _CLEARS:
        return None
    try:
        money = parse_price(text, chat.watches.market)
    except ValueError as error:
        raise ChatInputError(T.BAD_CEILING) from error
    if not money.is_positive:
        raise ChatInputError(T.BAD_CEILING)
    return str(money.amount)


def _check_name(text: str) -> str:
    name = " ".join(text.split())
    if not name or len(name) > MAX_NAME_LENGTH:
        raise ChatInputError(T.BAD_NAME.format(limit=MAX_NAME_LENGTH))
    return name


def _default_name(words: Sequence[str]) -> str:
    name = " ".join(words)
    return name if len(name) <= MAX_NAME_LENGTH else name[: MAX_NAME_LENGTH - 1].rstrip() + "…"


def parse_quick(text: str, chat: WatchChat) -> dict[str, object]:
    """The fields given in one line: ``palavras; sem: palavras; até: preço; nome: texto``.

    Only the parts present are returned, so an edit changes only what was typed.
    """
    fields: dict[str, object] = {}
    for raw_part in text.split(";"):
        part = raw_part.strip()
        if not part:
            continue
        key, sep, value = part.partition(":")
        key = _fold(key) if sep else ""
        if key in {"sem", "ignorar"}:
            fields["excluded_words"] = _parse_excluded(value)
        elif key in {"até", "ate", "max", "preço", "preco"}:
            fields["max_price"] = parse_ceiling(value, chat)
        elif key == "nome":
            fields["name"] = _check_name(value)
        elif key in {"", "palavras"} and "required_words" not in fields:
            fields["required_words"] = parse_words(value if sep else part)
        else:
            raise ChatInputError(T.BAD_QUICK.format(part=part[:40]))
    return fields


def _fields_of(watch: SubscriberWatch) -> dict[str, object]:
    criteria = watch.draft.criteria
    return {
        "name": watch.draft.name,
        "required_words": list(criteria.required_words),
        "excluded_words": list(criteria.excluded_words),
        "max_price": None if criteria.max_price is None else str(criteria.max_price.amount),
        "niches": sorted(criteria.niches),
        "retailers": sorted(criteria.retailers),
    }


def _phrases(values: object) -> str:
    items = [str(item) for item in values] if isinstance(values, list | tuple) else []
    if not items:
        return T.EMPTY
    return ", ".join(f"“{item}”" if " " in item else item for item in items)


def _token() -> str:
    return secrets.token_urlsafe(9)


def _cb(*parts: object) -> str:
    return ":".join((CALLBACK_PREFIX, *(str(part) for part in parts)))


@dataclass(frozen=True, slots=True)
class _Out:
    replies: tuple[ChatReply, ...]
    toast: str | None = None


def _say(text: str, *rows: tuple[Button, ...], edit: int | None = None) -> _Out:
    return _Out((ChatReply(text, rows, edit),))


@dataclass
class WatchChat:
    """One conversation layer over ``SubscriberWatches`` for typed commands and buttons."""

    watches: SubscriberWatches
    owners: OwnerResolver
    sessions: WatchChatSessions
    suggestions: WatchSuggestions | None = None
    session_ttl: timedelta = DEFAULT_SESSION_TTL
    token_factory: Callable[[], str] = field(default=_token)

    # -- entry point -------------------------------------------------------------------------

    def handle(self, update: ChatUpdate) -> ChatResponse:
        """The replies for one validated private-chat update, in order."""
        if not isinstance(update, ChatText | ButtonTap):
            raise TypeError(f"expected ChatText or ButtonTap, got {type(update).__name__}.")
        owner = check_owner(self.owners.owner_of(update.chat))
        try:
            if isinstance(update, ButtonTap):
                out = self._tap(owner, update.data, update.message_id)
            else:
                out = self._text(owner, update.text[:_MAX_INPUT])
        except WatchStoreBusyError:
            _log.warning("subscriber watch store busy; nothing changed")
            out = _Out((ChatReply(T.BUSY),), T.BUSY)
        answer = TapAnswer(update.callback_id, out.toast) if isinstance(update, ButtonTap) else None
        return ChatResponse(out.replies, answer)

    # -- sessions ----------------------------------------------------------------------------

    def _now(self) -> datetime:
        return self.watches.clock()

    def _session(self, owner: str) -> ChatSession | None:
        return self.sessions.get(owner, now=self._now())

    def _save_session(self, owner: str, session: ChatSession) -> None:
        self.sessions.put(owner, replace(session, expires_at=self._now() + self.session_ttl))

    def _fresh(self, owner: str, **changes: object) -> ChatSession:
        """A session without draft or pending summary, keeping the confirmed-token memory."""
        previous = self._session(owner)
        completed = previous.completed if previous is not None else ()
        base = ChatSession(expires_at=self._now(), completed=completed)
        return replace(base, **changes)  # type: ignore[arg-type]

    # -- typed text --------------------------------------------------------------------------

    def _text(self, owner: str, text: str) -> _Out:
        stripped = text.strip()
        command = _COMMAND.match(stripped)
        if command is not None:
            return self._command(owner, command.group(1).casefold(), (command.group(2) or ""))
        session = self._session(owner)
        if session is not None and session.step is not None:
            return self._answer_step(owner, session, stripped)
        return self._help()

    def _command(self, owner: str, name: str, args: str) -> _Out:
        args = args.strip()
        if name in {"start", "ajuda", "help", "menu"}:
            return self._help()
        if name in {"alertas", "lista"}:
            return self._list(owner)
        if name == "cancelar":
            return self._cancel_all(owner)
        if name == "novo":
            if not args:
                return self._start_wizard(owner)
            return self._guarded(lambda: self._quick_create(owner, args))
        if name in {"editar", "pausar", "retomar", "excluir", "mensagem"}:
            return self._positional(owner, name, args)
        return _say(T.UNKNOWN_COMMAND + "\n\n" + T.HELP, self._menu_row())

    def _positional(self, owner: str, name: str, args: str) -> _Out:
        position_text, rest = (*args.split(None, 1), "", "")[:2]
        if not _is_number(position_text):
            return _say(T.NEEDS_POSITION.format(command=name))
        watches = self.watches.list(owner)
        position = int(position_text)
        if not 1 <= position <= len(watches):
            return _say(T.BAD_POSITION.format(position=position))
        watch = watches[position - 1]
        rest = rest.strip()
        if name == "pausar":
            return self._set_status(owner, watch.id, watch.revision, pause=True)
        if name == "retomar":
            return self._set_status(owner, watch.id, watch.revision, pause=False)
        if name == "excluir":
            return self._confirm_delete(owner, watch)
        if name == "mensagem":
            if not rest:
                return self._ask_template(owner, watch)
            if _fold(rest) in _DEFAULT_WORDS:
                return self._summary_default_template(owner, watch)
            return self._summary_template(owner, watch, rest)
        if not rest:
            return self._edit_menu(watch)
        return self._guarded(lambda: self._quick_edit(owner, watch, rest))

    def _guarded(self, action: Callable[[], _Out]) -> _Out:
        try:
            return action()
        except ChatInputError as error:
            return _say(str(error))

    def _quick_create(self, owner: str, args: str) -> _Out:
        fields = parse_quick(args, self)
        if "required_words" not in fields:
            raise ChatInputError(T.BAD_WORDS)
        fields.setdefault("name", _default_name(fields["required_words"]))  # type: ignore[arg-type]
        return self._summary_draft(owner, PendingAction.CREATE, fields)

    def _quick_edit(self, owner: str, watch: SubscriberWatch, args: str) -> _Out:
        fields = {**_fields_of(watch), **parse_quick(args, self)}
        return self._summary_draft(
            owner, PendingAction.EDIT, fields, watch_id=watch.id, revision=watch.revision
        )

    def _help(self) -> _Out:
        return _say(T.HELP, self._menu_row())

    def _menu_row(self) -> tuple[Button, ...]:
        return (Button(T.MENU_NEW, _cb("new")), Button(T.MENU_LIST, _cb("list")))

    def _cancel_all(self, owner: str) -> _Out:
        session = self._session(owner)
        if session is None or (session.step is None and session.pending is None):
            return _say(T.NOTHING_TO_CANCEL, self._menu_row())
        self._save_session(owner, self._fresh(owner))
        return _say(T.CANCELLED, self._menu_row())

    # -- guided steps ------------------------------------------------------------------------

    def _start_wizard(self, owner: str) -> _Out:
        self._save_session(owner, self._fresh(owner, step=WatchStep.WORDS))
        return self._ask(WatchStep.WORDS)

    def _ask(self, step: WatchStep, *, current: str = "") -> _Out:
        cancel = Button(T.CANCEL, _cb("stop"))
        if step is WatchStep.WORDS:
            return _say(T.ASK_WORDS, (cancel,))
        if step is WatchStep.EXCLUDED:
            return _say(T.ASK_EXCLUDED, (Button(T.NONE_EXCLUDED, _cb("skip", "x")), cancel))
        if step is WatchStep.CEILING:
            return _say(T.ASK_CEILING, (Button(T.NO_CEILING, _cb("skip", "c")), cancel))
        if step is WatchStep.NAME:
            return _say(T.ASK_NAME.format(limit=MAX_NAME_LENGTH), (cancel,))
        return _say(
            T.ASK_TEMPLATE.format(fields=_FIELDS_TEXT, current=current),
            (Button(T.DEFAULT_TEMPLATE, _cb("dflt")), cancel),
        )

    def _answer_step(self, owner: str, session: ChatSession, text: str) -> _Out:
        step = session.step
        if step is WatchStep.TEMPLATE:
            watch = self._owned_or_none(owner, session.watch_id)
            if watch is None or watch.revision != session.expected_revision:
                self._save_session(owner, self._fresh(owner))
                return self._stale_watch(watch)
            return self._summary_template(owner, watch, text)
        try:
            value = self._parse_step(step, text)
        except ChatInputError as error:
            return _say(str(error))
        return self._advance(owner, session, step, value)

    def _parse_step(self, step: WatchStep | None, text: str) -> object:
        if step is WatchStep.WORDS:
            return parse_words(text)
        if step is WatchStep.EXCLUDED:
            return _parse_excluded(text)
        if step is WatchStep.CEILING:
            return parse_ceiling(text, self)
        return _check_name(text)

    def _advance(
        self, owner: str, session: ChatSession, step: WatchStep | None, value: object
    ) -> _Out:
        key = {
            WatchStep.WORDS: "required_words",
            WatchStep.EXCLUDED: "excluded_words",
            WatchStep.CEILING: "max_price",
            WatchStep.NAME: "name",
        }[step]  # type: ignore[index]
        fields = {**session.fields, key: value}
        creating = session.watch_id is None
        if creating and step is WatchStep.WORDS:
            fields["name"] = _default_name(value)  # type: ignore[arg-type]
        following = {WatchStep.WORDS: WatchStep.EXCLUDED, WatchStep.EXCLUDED: WatchStep.CEILING}
        if creating and step in following:
            next_step = following[step]  # type: ignore[index]
            self._save_session(owner, replace(session, step=next_step, fields=fields))
            return self._ask(next_step)
        if creating:
            return self._summary_draft(owner, PendingAction.CREATE, fields)
        return self._summary_draft(
            owner,
            PendingAction.EDIT,
            fields,
            watch_id=session.watch_id,
            revision=session.expected_revision,
        )

    def _skip(self, owner: str, step: WatchStep) -> _Out:
        session = self._session(owner)
        # The button names its step: a double tap on "Nenhuma" never skips the ceiling.
        if session is None or session.step is not step:
            return _Out((ChatReply(T.EXPIRED, (self._menu_row(),)),), T.EXPIRED)
        value: object = [] if session.step is WatchStep.EXCLUDED else None
        return self._advance(owner, session, session.step, value)

    def _stop(self, owner: str) -> _Out:
        session = self._session(owner)
        if session is None or session.step is None:
            return _say(T.NOTHING_TO_CANCEL, self._menu_row())
        self._save_session(owner, self._fresh(owner))
        return _say(T.CANCELLED, self._menu_row())

    # -- summaries ---------------------------------------------------------------------------

    def _summary_draft(
        self,
        owner: str,
        action: PendingAction,
        fields: Mapping[str, object],
        *,
        watch_id: str | None = None,
        revision: int | None = None,
    ) -> _Out:
        try:
            self.watches.draft(fields)
        except ValueError:  # the parsers keep to the limits; this is the last guard
            return _say(T.BAD_DRAFT)
        suggestions = self._suggest(owner, fields) if action is PendingAction.CREATE else ()
        pending = PendingConfirmation(
            token=self.token_factory(),
            action=action,
            fields=dict(fields),
            watch_id=watch_id,
            expected_revision=revision,
            suggestions=suggestions,
        )
        return self._show_pending(owner, pending)

    def _show_pending(
        self, owner: str, pending: PendingConfirmation, *, edit: int | None = None
    ) -> _Out:
        self._save_session(owner, self._fresh(owner, pending=pending))
        return _Out((self._pending_reply(pending, edit=edit),))

    def _pending_reply(self, pending: PendingConfirmation, *, edit: int | None) -> ChatReply:
        token = pending.token
        save_label = T.DELETE if pending.action is PendingAction.DELETE else T.SAVE
        confirm_row = (Button(save_label, _cb("ok", token)), Button(T.CANCEL, _cb("no", token)))
        if pending.action in {PendingAction.CREATE, PendingAction.EDIT}:
            fields = pending.fields or {}
            lines = [
                T.SUMMARY_CREATE
                if pending.action is PendingAction.CREATE
                else T.SUMMARY_EDIT.format(name=fields.get("name", ""))
            ]
            lines.extend(self._field_lines(fields))
            rows: list[tuple[Button, ...]] = []
            if pending.suggestions:
                lines.extend(["", T.SUGGESTIONS])
                for index, suggestion in enumerate(pending.suggestions):
                    lines.append(f"• {suggestion.label}: {suggestion.evidence}")
                    chosen = suggestion.key in pending.accepted
                    label = (T.SUGGESTION_ON if chosen else T.SUGGESTION_OFF).format(
                        label=suggestion.label
                    )
                    rows.append((Button(label[:64], _cb("sg", token, index)),))
            lines.extend(["", T.ONLY_YOU])
            return ChatReply("\n".join(lines), (*rows, confirm_row), edit)
        return ChatReply(pending.summary, (confirm_row,), edit)

    def _field_lines(self, fields: Mapping[str, object]) -> list[str]:
        ceiling = fields.get("max_price")
        lines = [
            T.FIELD_NAME.format(value=fields.get("name", "")),
            T.FIELD_WORDS.format(value=_phrases(fields.get("required_words"))),
            T.FIELD_EXCLUDED.format(value=_phrases(fields.get("excluded_words"))),
            T.FIELD_CEILING.format(
                value=T.NO_LIMIT if ceiling is None else self._price(str(ceiling))
            ),
        ]
        for key, label in (("niches", T.FIELD_NICHES), ("retailers", T.FIELD_RETAILERS)):
            values = fields.get(key)
            if isinstance(values, list | tuple) and values:
                lines.append(label.format(value=", ".join(str(item) for item in values)))
        return lines

    def _price(self, amount: str) -> str:
        market = self.watches.market
        return format_price(Money(Decimal(amount), market.currency), market)

    def _suggest(self, owner: str, fields: Mapping[str, object]) -> tuple[VariantSuggestion, ...]:
        if self.suggestions is None:
            return ()
        try:
            found = tuple(self.suggestions.suggest(owner, dict(fields)))
        except Exception as error:  # a broken provider must leave manual setup usable
            _log.warning(
                "watch suggestions unavailable; manual setup continues",
                extra={"error_type": type(error).__name__},
            )
            return ()
        unique: dict[str, VariantSuggestion] = {}
        for item in found:
            if isinstance(item, VariantSuggestion) and item.key not in unique:
                unique[item.key] = item
        return tuple(unique.values())[:MAX_SUGGESTIONS]

    def _confirm_delete(self, owner: str, watch: SubscriberWatch) -> _Out:
        pending = PendingConfirmation(
            token=self.token_factory(),
            action=PendingAction.DELETE,
            watch_id=watch.id,
            expected_revision=watch.revision,
            summary=T.SUMMARY_DELETE.format(name=watch.draft.name),
        )
        return self._show_pending(owner, pending)

    def _ask_template(self, owner: str, watch: SubscriberWatch) -> _Out:
        self._save_session(
            owner,
            self._fresh(
                owner,
                step=WatchStep.TEMPLATE,
                watch_id=watch.id,
                expected_revision=watch.revision,
            ),
        )
        if watch.template is not None:
            current = watch.template.text
        else:
            current = T.CURRENT_DEFAULT.format(line=self._preview(owner, watch, None, default=True))
        return self._ask(WatchStep.TEMPLATE, current=current)

    def _summary_template(self, owner: str, watch: SubscriberWatch, text: str) -> _Out:
        try:
            preview = self._preview(owner, watch, text)
        except TemplateError:
            return _say(
                T.BAD_TEMPLATE.format(
                    fields=_FIELDS_TEXT, length=MAX_TEMPLATE_LENGTH, lines=MAX_TEMPLATE_LINES
                )
            )
        pending = PendingConfirmation(
            token=self.token_factory(),
            action=PendingAction.TEMPLATE,
            watch_id=watch.id,
            expected_revision=watch.revision,
            template_text=WatchTemplate(text).text,
            summary=T.SUMMARY_TEMPLATE.format(name=watch.draft.name, preview=preview),
        )
        return self._show_pending(owner, pending)

    def _summary_default_template(self, owner: str, watch: SubscriberWatch) -> _Out:
        preview = self._preview(owner, watch, None, default=True)
        pending = PendingConfirmation(
            token=self.token_factory(),
            action=PendingAction.DEFAULT_TEMPLATE,
            watch_id=watch.id,
            expected_revision=watch.revision,
            summary=T.SUMMARY_DEFAULT_TEMPLATE.format(name=watch.draft.name, preview=preview),
        )
        return self._show_pending(owner, pending)

    def _example_offer(self, watch: SubscriberWatch) -> Offer:
        """A made-up Offer for previews: the watch name at its ceiling (or a sample price)."""
        ceiling = watch.draft.criteria.max_price
        price = ceiling.amount if ceiling is not None else _PREVIEW_PRICE
        normalizer = OfferNormalizer(self.watches.market)
        money = Money(price, self.watches.market.currency)
        titles = (watch.draft.name, " ".join(watch.draft.criteria.required_words))
        for title in titles:  # the words always have letters or digits; a name may not
            try:
                return normalizer.normalize(
                    RawOffer(title=title, price=money, source="preview", observed_at=self._now())
                )
            except OfferError:
                continue
        raise AssertionError("required words always yield a preview title")  # pragma: no cover

    def _preview(
        self, owner: str, watch: SubscriberWatch, text: str | None, *, default: bool = False
    ) -> str:
        offer = self._example_offer(watch)
        if default:
            bare = replace(watch, template=None)
            return self.watches.formatter.subscriber_watch_line(SubscriberWatchMatch(bare, offer))
        return self.watches.preview(owner, watch.id, offer, text=text)

    # -- buttons -----------------------------------------------------------------------------

    def _tap(self, owner: str, data: str, message_id: int | None) -> _Out:
        parts = data.split(":")
        if len(parts) < 2 or parts[0] != CALLBACK_PREFIX:
            return self._expired()
        verb, args = parts[1], parts[2:]
        simple = {
            "menu": self._help,
            "list": lambda: self._list(owner),
            "new": lambda: self._start_wizard(owner),
            "stop": lambda: self._stop(owner),
            "dflt": lambda: self._default_from_step(owner),
        }
        if verb in simple and not args:
            return simple[verb]()
        if verb == "skip" and len(args) == 1 and args[0] in {"x", "c"}:
            return self._skip(owner, _STEP_CODES[args[0]])
        if verb in {"ok", "no"} and len(args) == 1:
            return self._confirm(owner, args[0], message_id, accept=verb == "ok")
        if verb == "sg" and len(args) == 2 and _is_number(args[1]):
            return self._toggle(owner, args[0], int(args[1]), message_id)
        return self._watch_tap(owner, verb, args, message_id)

    def _expired(self) -> _Out:
        return _Out((ChatReply(T.EXPIRED, (self._menu_row(),)),), T.EXPIRED)

    def _watch_tap(self, owner: str, verb: str, args: list[str], message_id: int | None) -> _Out:
        try:
            if verb == "show" and len(args) == 1:
                return self._show(owner, check_watch_id(args[0]), edit=message_id)
            if verb == "ef" and len(args) == 3 and args[0] in _STEP_CODES:
                step, watch_id, revision = _STEP_CODES[args[0]], args[1], args[2]
            elif len(args) == 2:
                step, watch_id, revision = None, args[0], args[1]
            else:
                return self._expired()
            check_watch_id(watch_id)
        except ValueError:
            return self._expired()
        if not _is_number(revision) or int(revision) < 1:
            return self._expired()
        expected = int(revision)
        if verb == "pause":
            return self._set_status(owner, watch_id, expected, pause=True, edit=message_id)
        if verb == "resume":
            return self._set_status(owner, watch_id, expected, pause=False, edit=message_id)
        if verb not in {"del", "edit", "ef", "msg", "dflt"}:
            return self._expired()
        watch = self._owned_or_none(owner, watch_id)
        if watch is None or watch.revision != expected:
            return self._stale_watch(watch)
        if verb == "del":
            return self._confirm_delete(owner, watch)
        if verb == "edit":
            return self._edit_menu(watch, edit=message_id)
        if verb == "msg":
            return self._ask_template(owner, watch)
        if verb == "dflt":
            return self._summary_default_template(owner, watch)
        self._save_session(
            owner,
            self._fresh(
                owner,
                step=step,
                fields=_fields_of(watch),
                watch_id=watch.id,
                expected_revision=watch.revision,
            ),
        )
        return self._ask(step)  # type: ignore[arg-type]

    def _default_from_step(self, owner: str) -> _Out:
        session = self._session(owner)
        if session is None or session.step is not WatchStep.TEMPLATE:
            return self._expired()
        watch = self._owned_or_none(owner, session.watch_id)
        if watch is None or watch.revision != session.expected_revision:
            self._save_session(owner, self._fresh(owner))
            return self._stale_watch(watch)
        return self._summary_default_template(owner, watch)

    def _toggle(self, owner: str, token: str, index: int, message_id: int | None) -> _Out:
        session = self._session(owner)
        pending = session.pending if session is not None else None
        if pending is None or pending.token != token or index >= len(pending.suggestions):
            return self._expired()
        key = pending.suggestions[index].key
        accepted = pending.accepted ^ {key}
        updated = replace(pending, accepted=accepted)
        self._save_session(owner, replace(session, pending=updated))  # type: ignore[arg-type]
        return _Out((self._pending_reply(updated, edit=message_id),))

    def _confirm(self, owner: str, token: str, message_id: int | None, *, accept: bool) -> _Out:
        session = self._session(owner)
        if session is not None and accept:
            done = dict(session.completed)
            if token in done:
                return self._already(owner, done[token], message_id)
        pending = session.pending if session is not None else None
        if pending is None or pending.token != token:
            return self._expired()
        if not accept:
            self._save_session(owner, self._fresh(owner))
            return _Out((ChatReply(T.CANCELLED, (self._menu_row(),), message_id),), T.CANCELLED)
        try:
            watch_id, text = self._apply(owner, pending)
        except FamilyLimitError:
            self._save_session(owner, self._fresh(owner))
            return _Out(
                (ChatReply(T.FAMILY_LIMIT, (self._menu_row(),), message_id),), T.FAMILY_LIMIT
            )
        except WatchRevisionConflictError:
            self._save_session(owner, self._fresh(owner))
            return self._stale_watch(self._owned_or_none(owner, pending.watch_id))
        except UnknownWatchError:
            self._save_session(owner, self._fresh(owner))
            return _Out((ChatReply(T.NOT_FOUND, (self._menu_row(),), message_id),), T.NOT_FOUND)
        except WatchRequestReusedError:
            self._save_session(owner, self._fresh(owner))
            return _Out((ChatReply(T.EXPIRED, (self._menu_row(),), message_id),), T.EXPIRED)
        except SuggestionsUnavailableError:
            self._save_session(owner, self._fresh(owner))
            return _Out(
                (ChatReply(T.SUGGESTIONS_FAILED, (self._menu_row(),), message_id),),
                T.SUGGESTIONS_FAILED,
            )
        completed = (*session.completed, (token, watch_id))[-_MAX_COMPLETED:]  # type: ignore[union-attr]
        self._save_session(owner, ChatSession(expires_at=self._now(), completed=completed))
        _log.info("subscriber watch saved from chat", extra={"action": pending.action.value})
        if watch_id is None:
            return _Out((ChatReply(text, (self._menu_row(),), message_id),), text)
        return self._show(owner, watch_id, edit=message_id, note=text)

    def _apply(self, owner: str, pending: PendingConfirmation) -> tuple[str | None, str]:
        action = pending.action
        request_id = pending.request_id
        if action is PendingAction.CREATE:
            fields: Mapping[str, object] = pending.fields or {}
            accepted = tuple(s for s in pending.suggestions if s.key in pending.accepted)
            if accepted and self.suggestions is not None:
                try:
                    fields = self.suggestions.apply(dict(fields), accepted)
                except Exception as error:
                    # Nothing is saved: the owner confirmed the variants, not a silent subset.
                    _log.warning(
                        "watch suggestions failed on confirm",
                        extra={"error_type": type(error).__name__},
                    )
                    raise SuggestionsUnavailableError from error
            watch = self.watches.create(owner, fields, request_id=request_id)
            return watch.id, T.SAVED
        # PendingConfirmation guarantees both for every action on an existing watch.
        watch_id = str(pending.watch_id)
        revision = int(pending.expected_revision or 0)
        if action is PendingAction.EDIT:
            self.watches.edit(
                owner,
                watch_id,
                pending.fields or {},
                expected_revision=revision,
                request_id=request_id,
            )
            return watch_id, T.EDITED
        if action is PendingAction.TEMPLATE:
            self.watches.set_template(
                owner,
                watch_id,
                pending.template_text or "",
                expected_revision=revision,
                request_id=request_id,
            )
            return watch_id, T.EDITED
        if action is PendingAction.DEFAULT_TEMPLATE:
            self.watches.restore_default_template(
                owner, watch_id, expected_revision=revision, request_id=request_id
            )
            return watch_id, T.EDITED
        deleted = self.watches.delete(owner, watch_id, expected_revision=revision)
        return None, T.DELETED if deleted else T.ALREADY_DELETED

    def _already(self, owner: str, watch_id: str | None, message_id: int | None) -> _Out:
        if watch_id is None or self._owned_or_none(owner, watch_id) is None:
            text = T.ALREADY_DELETED if watch_id is None else T.NOT_FOUND
            return _Out((ChatReply(text, (self._menu_row(),), message_id),), text)
        return self._show(owner, watch_id, edit=message_id, note=T.ALREADY_SAVED)

    # -- watches -----------------------------------------------------------------------------

    def _owned_or_none(self, owner: str, watch_id: str | None) -> SubscriberWatch | None:
        if watch_id is None:
            return None
        try:
            return self.watches.get(owner, watch_id)
        except UnknownWatchError:
            return None

    def _stale_watch(self, watch: SubscriberWatch | None) -> _Out:
        if watch is None:
            return _Out((ChatReply(T.NOT_FOUND, (self._menu_row(),)),), T.NOT_FOUND)
        card = self._card(watch)
        return _Out((ChatReply(T.STALE_WATCH), card), T.STALE_WATCH)

    def _set_status(
        self, owner: str, watch_id: str, expected: int, *, pause: bool, edit: int | None = None
    ) -> _Out:
        operation = self.watches.pause if pause else self.watches.resume
        try:
            watch = operation(owner, watch_id, expected_revision=expected)
        except UnknownWatchError:
            return _Out((ChatReply(T.NOT_FOUND, (self._menu_row(),)),), T.NOT_FOUND)
        except WatchRevisionConflictError:
            return self._stale_watch(self._owned_or_none(owner, watch_id))
        note = T.PAUSED_NOW if pause else T.RESUMED_NOW
        return _Out((self._card(watch, note=note, edit=edit),), note)

    def _show(
        self, owner: str, watch_id: str, *, edit: int | None = None, note: str | None = None
    ) -> _Out:
        watch = self._owned_or_none(owner, watch_id)
        if watch is None:
            return _Out((ChatReply(T.NOT_FOUND, (self._menu_row(),), edit),), T.NOT_FOUND)
        return _Out((self._card(watch, note=note, edit=edit),), note)

    def _card(
        self, watch: SubscriberWatch, *, note: str | None = None, edit: int | None = None
    ) -> ChatReply:
        lines = [note, ""] if note else []
        lines.extend(self._field_lines(_fields_of(watch)))
        lines.append(T.FIELD_STATUS.format(value=T.ACTIVE if watch.is_active else T.PAUSED))
        message = T.MESSAGE_DEFAULT if watch.template is None else T.MESSAGE_CUSTOM
        lines.append(T.FIELD_MESSAGE.format(value=message))
        wid, rev = watch.id, watch.revision
        toggle = (
            Button(T.PAUSE, _cb("pause", wid, rev))
            if watch.is_active
            else Button(T.RESUME, _cb("resume", wid, rev))
        )
        rows = (
            (toggle, Button(T.EDIT, _cb("edit", wid, rev))),
            (Button(T.MESSAGE, _cb("msg", wid, rev)), Button(T.DELETE, _cb("del", wid, rev))),
            (Button(T.MENU_LIST, _cb("list")),),
        )
        return ChatReply("\n".join(lines), rows, edit)

    def _edit_menu(self, watch: SubscriberWatch, *, edit: int | None = None) -> _Out:
        wid, rev = watch.id, watch.revision
        rows = (
            (
                Button(T.EDIT_WORDS, _cb("ef", "w", wid, rev)),
                Button(T.EDIT_EXCLUDED, _cb("ef", "x", wid, rev)),
            ),
            (
                Button(T.EDIT_CEILING, _cb("ef", "c", wid, rev)),
                Button(T.EDIT_NAME, _cb("ef", "n", wid, rev)),
            ),
            (Button(T.MENU_BACK, _cb("show", wid)),),
        )
        text = "\n".join(self._field_lines(_fields_of(watch)))
        return _Out((ChatReply(text, rows, edit),))

    def _list(self, owner: str) -> _Out:
        watches = self.watches.list(owner)
        if not watches:
            return _say(T.LIST_EMPTY, self._menu_row())
        lines = [T.LIST_HEADER]
        rows: list[tuple[Button, ...]] = []
        for position, watch in enumerate(watches[:MAX_LISTED], start=1):
            status = T.ACTIVE if watch.is_active else T.PAUSED
            name = watch.draft.name
            lines.append(T.LIST_ITEM.format(position=position, name=name, status=status))
            label = f"{position}. {watch.draft.name}"
            rows.append((Button(label[:64], _cb("show", watch.id)),))
        if len(watches) > MAX_LISTED:
            lines.append(T.LIST_MORE.format(count=len(watches) - MAX_LISTED))
        rows.append(self._menu_row()[:1])
        return _Out((ChatReply("\n".join(lines), tuple(rows)),))
