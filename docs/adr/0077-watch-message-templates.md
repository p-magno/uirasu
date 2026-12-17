# 0077. Configurable watch message templates

- **Date:** 2026-12-17
- **Status:** Accepted
- **Decides:** #204
- **Relates to:** ADR 0032, ADR 0076

## Context and decision

The owner chose constrained templates to customize the response to a matching promotion.
Provide a preview, allow listed fields such as product, price, ceiling and retailer, and
preserve the default message for unconfigured watches. Render values as data and keep
destination selection outside the template.

## Alternatives and consequences

Fixed text offers no customization. Free text lacks structured substitution. An expression
editor increases complexity and the abuse surface. Templates require validation, escaping
and documented behavior for unavailable values. Recipient scope is still open.
