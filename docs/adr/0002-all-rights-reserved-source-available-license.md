# 0002. All Rights Reserved (Source-Available) Public Repository

- **Date:** 2026-12-09
- **Status:** Accepted

## Context

The `uirasu` codebase is published publicly on GitHub so engineering recruiters and peers can inspect the domain model, ADRs, issue-to-PR workflow, test suite, and quality gates. At the same time, the author intends to keep ownership of the engine and does not intend to license or sell the automation to competing channel operators.

## Decision

Publish `uirasu` as **source-available with All Rights Reserved** (no OSI open-source license granting third-party copy, modification, or commercial redistribution rights). The README and license notice explicitly state that the code is publicly visible for reading, study, and portfolio review, with all rights reserved by the author.

**User rationale:** Protect the engine against direct commercial cloning while still displaying the full engineering trail publicly for career evaluation, keeping the option open to relicense to MIT in a future release if desired (whereas opening under MIT cannot be undone for previously published versions).

## Considered Options

- **MIT License:** Rejected for now because it grants unrestricted commercial reuse of the engine and cannot be revoked for already-published versions.
- **Apache License 2.0:** Rejected as unnecessary overhead for a solo portfolio project with no patent-grant or enterprise-contributor requirement.
- **GPL-3.0 / AGPL-3.0:** Rejected because copyleft adds friction with future private integrations and corporate reviewers without being needed while all rights remain reserved.

## Consequences

- README badges and documentation must accurately state `All Rights Reserved` and must never display an open-source license badge.
- External third-party pull requests cannot be legally merged without an explicit contributor agreement or future relicensing.
- Moving to a permissive license (such as MIT) in a later version remains straightforward and low-cost because all copyright belongs to a single author.
