# 0061. Mercado Livre and Magalu Offers Untagged for Now

- **Date:** 2026-12-13
- **Status:** Accepted
- **Amends:** ADR 0043 (item 2, for now)

## Context

The spike of #134 (`docs/affiliates/mercadolivre-magalu-spike.md`) found that the Mercado Livre affiliate terms only accept links Mercado Livre generates (1.6), forbid editing or shortening them (1.8), forbid automated access to the site (4.3 c), do not pay sales made with robots or software (3.1.2 c) and treat getting around the site's controls as fraud (2.5.2). The Magalu rules are not public, and the owner is not registered in the Magalu program yet.

## Decision

1. Mercado Livre and Magalu Offers go out without an affiliate tag (with their **Canonical URL**) for now.
2. Whether to generate Mercado Livre links with the owner's session (ADR 0043, path 2) is decided by the owner when the rest of the project is ready and working; #135 waits until then.

**User rationale:** The owner wants the rest of the project working first and the Mercado Livre decision taken last, when it is the only thing missing. His current answer is to keep the session path (ADR 0043, path 2); the final decision is taken at that point. Until then the offers still go out, untagged.

## Consequences

- No commission from Mercado Livre or Magalu until that decision.
- #135 moves from `v0.4.0` to `v0.5.0`.
