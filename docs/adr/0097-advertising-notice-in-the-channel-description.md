# 0097. The Advertising Notice Lives in the Channel Description, Not in Each Post

- **Date:** 2026-12-21
- **Status:** Accepted
- **Relates to:** ADR 0095

## Context

Affiliate programs ask that content which earns commission be identified as advertising. Shopee
states this in its Help Center (article 163046, read on 2026-12-21).

## Decision

The notice is written once, in each channel's description. Posts carry no advertising label. No code
changes.

**User rationale:** Posts stay short and clean, and the notice is in one place that is easy to keep
right.

## Considered Options

- **A label in every post that carries a tagged link:** the clearest identification, but it takes a
  line of every post.
- **A label only in Shopee posts:** meets the store that asks for it, but channels would look uneven.

## Consequences

- **This may not be enough:** Shopee requires the content that earns commission to be identified, and
  a description that a reader may never open can fall short of that. The account could be warned or
  lose commission. If so, the label moves into the posts in a later decision.
- The owner writes the description of each channel; the engine does not check it.
