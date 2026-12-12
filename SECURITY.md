<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Backend security policy
-->

# Security policy

## Supported versions

Only the release deployed at api.fluctara.com (the latest tagged release, cut from `main`) receives security fixes. Earlier
releases are replaced by the next release, never patched in place.

[Release evidence](docs/trust/release-evidence.md) identifies the application as `pkg:pypi/fluctara` with its release version.
The lifecycle record distinguishes publication from the confirmed end of support for a previous deployment.
A public advisory includes a paired CSAF VEX document for the same version.
An empty advisory list makes no claim about product impact.

## Reporting a vulnerability

E-mail **protoscience@anulum.li** with the subject `[security] fluctara`, a description, the affected route or file
and steps to reproduce. Do not open a public issue or discussion for a vulnerability.

## Response timeline

- Acknowledgement: within 48 hours
- Assessment: within 7 days
- Fix: within 30 days for critical, 90 days for non-critical findings

## Scope

- The Python package (`src/fluctara/`) and the Rust crates (`fluctara-rs/`)
- Deployment and operations tooling (`deploy/`, `tools/`)
- CI workflows (`.github/workflows/`) and the documentation site (`docs/site/`)

The Next.js web application has its own policy in the `fluctara.com` repository.

## Trust bundle

Threat model, data-flow map, claim registry, provenance policy and CycloneDX SBOMs live in
[`docs/trust/`](docs/trust/README.md).
