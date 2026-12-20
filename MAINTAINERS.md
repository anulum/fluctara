<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Maintainers and continuity
-->

# Maintainers

| Maintainer | GitHub | Affiliation | Role | Contact |
|---|---|---|---|---|
| Miroslav Šotek ([ORCID 0009-0009-3560-0851](https://orcid.org/0009-0009-3560-0851)) | [@anulum](https://github.com/anulum) | Anulum | Project lead and sole maintainer: architecture, review, releases, licensing and security responses | protoscience@anulum.li |

## Bus factor

The bus factor is **1**. Day-to-day engineering, landing and release mechanics are carried out by the project's
agentic engineering group under the lead's accountability, but only the project lead authorises a merge, a release, a
deployment or a security response. If the lead is unavailable, none of these happen until they return.

What a successor would find in this repository:

- every dependency pinned with hashes in the `requirements/ci/requirements-ci-*.txt` locks and `fluctara-rs/Cargo.lock`;
- the complete CI definition under `.github/workflows/`, which builds and tests from a clean checkout;
- the WebAssembly engine's recorded build recipe and provenance (`src/fluctara/static/wasm/PROVENANCE.json`), which an
  independent rebuild reproduces byte for byte;
- the governance, contribution and security documents listed below.

The repository belongs to the personal GitHub account `anulum`, so `.github/CODEOWNERS` names `@anulum` for every
path. A team can become a code owner only after the repository moves to an organisation.

- **Authority and decisions:** [GOVERNANCE.md](GOVERNANCE.md).
- **Security reports:** follow [SECURITY.md](SECURITY.md); never open a public issue for a vulnerability.
- **Questions and support:** [SUPPORT.md](SUPPORT.md).
- **Contributions:** [CONTRIBUTING.md](CONTRIBUTING.md).
- **Machine-readable security metadata:** [SECURITY-INSIGHTS.yml](SECURITY-INSIGHTS.yml) (OpenSSF Security Insights
  2.2.0).
