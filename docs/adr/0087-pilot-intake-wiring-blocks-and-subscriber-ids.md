# 0087. Pilot intake wiring, blocked subscribers and subscriber ids

- **Date:** 2026-12-17
- **Status:** Accepted
- **Decides:** #207 (connecting the watch chat to the Telegram intake)
- **Relates to:** ADR 0001, ADR 0072, ADR 0074, ADR 0082, ADR 0086

## Context

Connecting the watch chat to the Telegram intake (ADR 0086) raised three questions the earlier
records left open:

1. The engine runs in production from the private repository (`coletor/motor.py`), which reads
   the bot token and the PostHog keys from its own `credenciais.env` and composes the uirasu
   pieces; `python -m uirasu run` has no token and no PostHog.
2. Subscriber alerts go out through the Telegram Publisher of the private repository, which
   raises its own error on HTTP 403; uirasu could not tell that a person blocked the bot.
3. The `subscribers` table needs a key, and that key becomes the owner stored on every watch.

## Decision

The owner decided all three (2026-12-17):

1. **D1 B: uirasu offers the assembled piece; the private motor wires it.**
   `uirasu.app.watch_chat_intake.attach_watch_chat(engine, token=..., invite_code=..., ...)`
   receives the token, the invite code and the flags as arguments and reads no environment. The
   private motor reads them from `credenciais.env`, as it already does for PostHog (ADR 0074),
   and runs the returned intake as a task next to the Sources, in a later PR of that repository.
   *Owner's reason:* one place for each secret and the same pattern already used for PostHog.
2. **D2 A + D: a contract error and Telegram's own notice.** `RecipientBlockedError` joins the
   Publisher port (`ports/publisher.py`); the Telegram Publisher raises it on a 403 from a person
   (later PR in the private repository) and subscriber delivery marks that subscriber blocked.
   The same intake also reads `my_chat_member` updates: `kicked` marks the subscriber blocked and
   `member` unblocks them, without waiting for a send to fail.
   *Owner's reason:* a clear, testable contract instead of guessing from error text, plus
   Telegram's direct notice so a block is known even before the next alert.
3. **D3 B: a random owner id of our own.** Each subscriber gets `s-` and 16 random hex digits as
   the owner of their watches; the Telegram user id lives only in a unique column of the
   `subscribers` table.
   *Owner's reason:* the personal id stays in one table, and another channel (ADR 0079) can be
   attached later without rewriting every watch.

With the flag off, or while PostHog fails, the intake reads no update: messages wait at Telegram
(up to 24 hours) and are read when the intake opens again.

## Alternatives and consequences

- D1: reading new environment variables in `python -m uirasu run` would make a uirasu-only test
  easier but keep a second copy of the token; doing both adds that copy too. With B, the pilot
  only runs for real after the private motor PR.
- D2: sending subscriber alerts through the chat's own sender would see the 403 directly but
  lose the Publisher's photo and formatting and duplicate the sending code; checking `status ==
  403` on any error has no contract and breaks silently when the plugin changes. With A, the
  private Publisher must raise the new error before blocks seen on sends are recorded.
- D3: deriving the owner from the Telegram id (`tg-123`) is simpler but copies personal data to
  every watch row and to anything that names the owner. The random id costs one lookup per
  update through the `subscribers` table.
