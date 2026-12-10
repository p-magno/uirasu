# Security Policy

## Supported Versions

Uirasu is currently in pre-release development (`v0.1.0` in progress). Security
fixes are applied directly to the `main` branch.

| Version | Supported |
| --- | --- |
| `main` (pre-release `v0.1.0`) | Yes |
| Earlier snapshots | No |

## Reporting a Vulnerability

**Please do not report security vulnerabilities through public GitHub issues,
discussions, or pull requests.**

To report a vulnerability privately:

1. **Preferred channel — GitHub Private Vulnerability Reporting:** Use the
   **Report a vulnerability** button under this repository's **Security** tab
   (`https://github.com/p-magno/uirasu/security/advisories/new`).
2. **Fallback channel:** If private advisories are temporarily unavailable,
   contact the repository maintainer (`@p-magno`) through a private channel
   listed on the maintainer's GitHub profile without publishing exploit details
   publicly.

### What to Include

To help reproduce and fix the issue quickly, please include:

- A concise description of the vulnerability and its potential impact.
- Minimal reproduction steps, proof of concept, or affected file/line
  references.
- The affected commit SHA or version.
- Any suggested mitigation, if you have one.

Please do not include real third-party credentials, private channel data, or
personally identifiable information in your report.

### Response Expectations

- **Initial acknowledgement:** within 5 business days.
- **Triage & status updates:** communicated privately through the advisory
  thread as investigation progresses.
- **Coordinated disclosure:** once a fix is verified and merged, disclosure
  details will be coordinated with the reporter.

## Scope

### In Scope

- Code, configuration loaders, and domain logic in this repository
  (`src/uirasu/` as modules are added).
- URL canonicalization, redirect resolution, and SSRF protections planned for
  the Egress HTTP Gateway ([ADR 0003](docs/adr/0003-permitted-sources-and-legitimate-egress-gateway.md),
  [ADR 0015](docs/adr/0015-aiohttp-and-protego-for-the-egress-gateway.md)).
- Structural enforcement of the self-referral compliance guard
  ([ADR 0006](docs/adr/0006-canonical-url-and-affiliator-self-referral-guard.md)).
- Accidental exposure of secrets, API tokens, credentials, local machine paths,
  or private source identifiers in this public repository
  ([ADR 0001](docs/adr/0001-public-private-boundary-and-entry-points.md)).
- Known vulnerabilities in declared project dependencies (audited via
  `pip-audit` and Dependabot once the Python package and CI pipeline land in
  `v0.1.0`).

### Out of Scope

- Third-party retailers, affiliate networks, or external messaging platforms.
- External private plugins or operational configurations hosted outside this
  repository.
- Denial-of-service reports against third-party services.

## Security & Compliance by Design

Uirasu enforces strict architectural boundaries documented in its ADRs:

- **Zero secrets in the public repository ([ADR 0001](docs/adr/0001-public-private-boundary-and-entry-points.md)):**
  All credentials, sessions, private channel lists, and real offer history live
  exclusively outside this repository in a separate private integration.
- **Permitted sources only ([ADR 0003](docs/adr/0003-permitted-sources-and-legitimate-egress-gateway.md)):**
  Uirasu never implements HTTP 403 circumvention, anti-bot evasion, or CAPTCHA
  bypassing.
- **Self-referral compliance guard ([ADR 0006](docs/adr/0006-canonical-url-and-affiliator-self-referral-guard.md)):**
  Personal resale destinations always receive a clean `Canonical URL` and are
  structurally prevented from passing through an `Affiliator`.
