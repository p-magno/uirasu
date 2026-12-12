# 0038. Post State Survives Restarts

- **Date:** 2026-12-12
- **Status:** Accepted
- **Decides:** #118

## Context

After handling a post, the Engine still needs three things about it: the seller data the Source gave (Seller Reliability, ADR 0005), the comments received under it (the community signal of the general channel, ADR 0030), and the alert each publication carried (a Phase 2 edit renders the whole message again, ADR 0036). Until now the Engine kept them only in memory. With `python -m uirasu run --database`, a restart lost them: comments on a post seen before the restart were dropped as "comments on a skipped post", and `add_details` raised `KeyError` for earlier publications.

## Decision

The `OfferRepository` port (ADR 0034) stores all three, and the Engine keeps no per-post state in memory:

- `save(..., seller=...)` stores the post's `SellerInfo` with its Offer, and `StoredOffer.seller` returns it;
- `add_comments(source, post_id, comments)` appends comments in arrival order, and `StoredOffer.comments` returns them all;
- `Publication.alert` (`PublishedAlert`) records the alert kind and what a Resale Opportunity found: the `curated_item_id` of a curated item, or the `anomaly_median` and `anomaly_samples` of a Price Anomaly. A Phase 2 edit rebuilds the curated opportunity from the current configuration and the Price Anomaly from the stored median.

SQLite migration `0002_post_state.sql` (ADR 0014) adds the `seller` column to `offer_posts` and the tables `post_comments` and `publication_alerts`. A database at version 1 upgrades without losing rows. What version 1 never stored stays unknown: its earlier posts have no seller data, so their seller counts as `unreported` (a `caution` seller of such a post no longer suppresses its resale alerts), and its earlier publications have no alert and are edited as the Offer's classification.

**User rationale:** The owner chose to store this state in the database so that after a restart uirasu continues exactly where it stopped: purchase comments split across a restart still make a Great Deal, and a Phase 2 edit still reaches every earlier publication with its alert.

## Considered Options

- **Recalculate without storing:** rebuild the alert kind from the stored Offer after a restart and start the comment count again. No schema change, but the comments before the restart are lost and a `caution` seller turns into an unreported one.
- **Leave it for later:** only correct the Engine docstring, which claimed the runner persisted this state, and keep the behaviour.

## Consequences

- A Destination removed from the configuration is noted and its publication is not edited; a curated item that no longer gives a Resale Opportunity is edited without its margin, with a note.
- Every adapter of `OfferRepository`, public or private, must implement `add_comments` and the `seller` argument; the contract tests check both, plus the alert round trip.
