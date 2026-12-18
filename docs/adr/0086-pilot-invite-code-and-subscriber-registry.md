# 0086. Pilot invite code and subscriber registry

- **Date:** 2026-12-17
- **Status:** Accepted
- **Decides:** #207 (Telegram intake for the watch chat)
- **Relates to:** ADR 0076, ADR 0078, ADR 0082, ADR 0084

## Context and decision

Connecting the watch chat (ADR 0080) to the Telegram intake (ADR 0082) needs two
choices that earlier records left open: who may join the free pilot and where the bot
keeps who each subscriber is.

**Who joins: an invite code.** A person joins by sending `/start <code>` in a private
chat with the bot. The owner shares the code, for example in the Uirasu channel, so the
pilot grows without approving people one by one, and replacing the code closes the door
to newcomers without removing those already in. Without a valid code the bot explains
how to get one and stores nothing. The code is a secret kept outside the repository.
The intake also sits behind a feature flag (ADR 0074) that stops it at once.

**Where subscribers live: a table in the watch store.** A `subscribers` table in the
same SQLite store as the watches (ADR 0076) records the Telegram user id, when the person
joined, and whether they stopped (`/parar`) or blocked the bot. The owner of a watch is
that subscriber, and alert delivery reads the private address from this table, so
joining, stopping and coming back are recorded and one database is backed up.

## Alternatives and consequences

An allowlist of Telegram ids gives full control but needs the owner to collect and edit
every id. An open bot measures real demand but has no barrier against abuse and makes
queue volume unpredictable. Checking channel membership keeps the pilot with the real
audience but makes the bot a channel administrator and calls Telegram on every join.

Keeping nothing but the id needs no new data, but cannot remember who stopped or blocked
the bot, so stopping would mean deleting every watch. A configuration file is easy to
read but the bot could not register anyone by itself.

A leaked code lets outsiders in until it is replaced. The registry adds one migration to
the watch store, and its rows are personal data: they stay out of logs and editorial
state.
