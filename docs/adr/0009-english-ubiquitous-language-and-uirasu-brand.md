# 0009. English Ubiquitous Language and the Uirasu Brand Identity

- **Date:** 2026-12-09
- **Status:** Accepted

## Context

The public repository is intended for an international software engineering portfolio (targeting global remote roles) and future expansion into Portuguese, European, and US deal markets. Before the first public commit or GitHub remote is created, both the repository language and brand/repository name must be fixed, because changing identifiers, ADRs, issues, and domain language later carries high rewriting cost.

## Decision

1. **100% English in the public repository:** Code, identifiers, `GLOSSARY.md`, ADRs (`docs/adr/`), `README.md`, Conventional Commits, GitHub issues, and pull requests are written in English so Ubiquitous Language stays consistent between documentation and code and international reviewers can inspect the full engineering trail without language barriers. The engine itself remains locale-agnostic and processes offers in any language (Portuguese, English, Spanish, German, etc.).
2. **Brand and repository name — `uirasu` (Python package `uirasu`):** Rename the public project from `bot-promocoes` to **`uirasu`**, the international ASCII spelling of *Uiraçu* — the Tupi-Guarani name of the Brazilian Harpy Eagle (*Harpia harpyja*, literally "great bird").

**User rationale:** Universalize the repository for international career opportunities and multi-country expansion while adopting a short, distinctive brand rooted in an authentic Brazilian symbol with clear visual identity potential (harpy crest motif) and no collisions across technology brands, GitHub packages, or primary domains.

## Considered Options

- **Repository language:**
  - *All Portuguese (`pt-BR`):* Rejected because it limits readability for international recruiters and diverges from future US/EU expansion.
  - *Hybrid (English code, Portuguese docs/issues):* Rejected because it breaks Ubiquitous Language consistency and leaves ADRs/issues unreadable to non-Portuguese reviewers.
- **Project / brand names:**
  - *`bot-promocoes`:* Rejected as Portuguese-only and sounding like a generic scraper/bot script.
  - *`deal-radar`, `deal-scout`, `deal-foundry`, `deal-relay`, `deal-mesh`, `deal-stream`, `pricedelta`:* Descriptive engineering names; set aside in favor of a short, ownable brand name with domain and visual identity potential.
  - *`kestrel` and `mercury`:* Liked conceptually, but rejected due to major brand collisions (Microsoft's ASP.NET Core Kestrel server and Mercury fintech bank).
  - *`harpio`, `harpia`, `harpix`, `harpyja`, `carcara`, `guara`, `seriema`, `japim`, `suindara`:* Checked for brand collisions and rejected because active Brazilian tech, HR-AI (`harpio.com.br`), e-commerce, or consumer-review companies already operate under those names.
  - *`mervio`, `deltra`, `pryzo`, `alcedo`, `saker`, `mercator`, `quirio`, `sparver`, `acauan`, `ariramba`:* Clean alternatives considered; `uirasu` was chosen for its authentic Brazilian Harpy Eagle origin, short 6-letter spelling, clean international handles (`@uirasu_tech`, `@uirasu_us`, `@uirasu_pt`), and zero observed tech/domain collisions.

## Consequences

- The local working directory and future GitHub repository will use `uirasu` (with the private companion repository remaining separate for sources and credentials).
- An optional `README.pt-BR.md` link may be added later if desired, while English remains the canonical source of truth.
- Visual identity exploration (logo variations based on the Harpy Eagle crest and `docs/DESIGN-SYSTEM.md`) will follow the multi-variation workflow without blocking core `v0.1.0` engineering.

## Correction (2026-12-12)

The availability check behind this ADR did not cover domains correctly: `uirasu.com` has been registered by a third party since 2025-11-05 (a registrar parking page with no product or brand). `uirasu.com.br`, `.net`, `.app`, `.dev`, `.io` and `.org` were free on 2026-12-12 (ADR 0057).
