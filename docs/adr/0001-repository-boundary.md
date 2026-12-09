<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — ADR 0001: repository boundary
-->

# ADR 0001 — Backend and frontend live in separate repositories

- **Status:** accepted (records the existing structure, 2026-11-18)

## Context

The product has a backend service (Python orchestration with Rust crates exposed through PyO3) and a browser
application. They use different toolchains, release mechanics (a systemd service on the production host versus
static files behind Caddy) and test infrastructure.

## Decision

The backend lives in this repository and is released with `deploy/release.sh` from an exact published commit; the
browser application lives in the `fluctara.com` repository and is released as a static export. They share only the
HTTP and WebSocket API. Each repository has its own CI, release script and release SHA; a release of one never implies
a release of the other.

## Consequences

- The API contract is the boundary: caller-visible refusals and capability identifiers are tested over HTTP here, and
  the frontend checks its own API consumption.
- Routes the backend links to from e-mail must exist in the frontend release; its release script refuses a build that
  lacks them.
- Security policies, changelogs and governance files exist in both repositories.
