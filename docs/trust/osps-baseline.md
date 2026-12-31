<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — OpenSSF OSPS Baseline record
-->

# OpenSSF OSPS Baseline record

This record compares the project with every requirement that the OpenSSF Open Source Project
Security Baseline, release [v2026.08.28](https://github.com/ossf/security-baseline/tree/v2026.08.28),
applies at maturity level 3. It is a self-assessment, not a certificate. The project does not
conform to level 3: 7 of 62 requirements are not met, 4 are partly met and 1 waits for the
owner's confirmation. 50 are met.

Some gaps follow from decisions. One maintainer develops the project and lands changes directly on
`main`, so branch review by a second person is not possible. The others are listed so that they can
be closed: a signature for every release asset, a rotation rule for credentials, a review rule for new
collaborators, a legal assertion by contributors, and generated engines in the repository.

The project consists of two codebases: this repository, `anulum/fluctara`, with the service, the
engines and the public site; and `anulum/fluctara.com`, with the web application.

## Requirements

### Access control

| Requirement | Status | Evidence or gap |
| --- | --- | --- |
| OSPS-AC-01.01 | Unconfirmed | GitHub asks contributors for two-factor sign-in; the owner has to confirm the state of the account. |
| OSPS-AC-02.01 | Met | The host grants a new collaborator only the role chosen by hand; the repository has no collaborator beside the lead. |
| OSPS-AC-03.01 | Not met | Deliberate: the owner lands directly on `main`. `required-gate` is a required check that the administrator bypasses. |
| OSPS-AC-03.02 | Met | Branch protection forbids deleting and force-pushing `main`. |
| OSPS-AC-04.01 | Met | The repository's default workflow token is read-only, and workflows declare `contents: read`. |
| OSPS-AC-04.02 | Met | Only the CodeQL, signing and Pages workflows ask for more, and signing runs in a job of its own. |

### Build and release

| Requirement | Status | Evidence or gap |
| --- | --- | --- |
| OSPS-BR-01.01 | Met | No `run` step inserts an event's title, body, label, reference or message into a command. |
| OSPS-BR-01.03 | Met | No workflow uses `pull_request_target`, and none reads a repository secret. |
| OSPS-BR-01.04 | Met | Manual runs take no free-text input; release names are compared with the version in [pyproject.toml](../../pyproject.toml). |
| OSPS-BR-02.01 | Met | Releases carry semantic version tags. |
| OSPS-BR-02.02 | Met | Each release names its version; packaged files carry it in their names. |
| OSPS-BR-03.01 | Met | The site, the API and the repository are served over HTTPS only. |
| OSPS-BR-03.02 | Met | Releases are distributed by GitHub over HTTPS. |
| OSPS-BR-04.01 | Met | [CHANGELOG.md](../../CHANGELOG.md) describes every release. |
| OSPS-BR-05.01 | Met | Builds install with pip, uv and Cargo from hash-locked files. |
| OSPS-BR-06.01 | Partial | The packages of 0.5.0, 0.5.1 and 0.5.2 are on their GitHub releases with [signatures and provenance](provenance.md); the lifecycle declarations beside them are not signed. |
| OSPS-BR-07.02 | Not met | Storage and access are described in the [data flow](data-flow.md); a rotation rule is an open owner decision. |

### Documentation

| Requirement | Status | Evidence or gap |
| --- | --- | --- |
| OSPS-DO-01.01 | Met | The product manual under [docs/manual](../manual/index.md). |
| OSPS-DO-02.01 | Met | [SUPPORT.md](../../SUPPORT.md) and the issue templates. |
| OSPS-DO-03.01 | Met | [Verify release packages](../../CONTRIBUTING.md) gives the commands. |
| OSPS-DO-03.02 | Met | The same commands name the workflow, tag and commit that must have signed. |
| OSPS-DO-04.01 | Met | [SECURITY.md](../../SECURITY.md) supports the latest release until the next replaces it. |
| OSPS-DO-05.01 | Met | [SECURITY.md](../../SECURITY.md) and the [lifecycle record](release-evidence.md). |
| OSPS-DO-06.01 | Met | [CONTRIBUTING.md](../../CONTRIBUTING.md), dependency groups and locks. |
| OSPS-DO-07.01 | Met | [CONTRIBUTING.md](../../CONTRIBUTING.md), development setup. |

### Governance

| Requirement | Status | Evidence or gap |
| --- | --- | --- |
| OSPS-GV-01.01 | Met | [MAINTAINERS.md](../../MAINTAINERS.md) names the one person with access. |
| OSPS-GV-01.02 | Met | [MAINTAINERS.md](../../MAINTAINERS.md) and [GOVERNANCE.md](../../GOVERNANCE.md). |
| OSPS-GV-02.01 | Met | GitHub Discussions and issues are open to everyone. |
| OSPS-GV-03.01 | Met | [GOVERNANCE.md](../../GOVERNANCE.md) and [CONTRIBUTING.md](../../CONTRIBUTING.md). |
| OSPS-GV-03.02 | Met | [CONTRIBUTING.md](../../CONTRIBUTING.md) lists the required checks. |
| OSPS-GV-04.01 | Not met | No rule says how a future collaborator is reviewed; an open owner decision. |

### Legal

| Requirement | Status | Evidence or gap |
| --- | --- | --- |
| OSPS-LE-01.01 | Not met | Commits carry an attribution line, but contributors assert no legal authorisation; an open owner decision. |
| OSPS-LE-02.01 | Met | AGPL-3.0-or-later, approved by the OSI. |
| OSPS-LE-02.02 | Met | Released files carry the same licence; a commercial licence is offered beside it. |
| OSPS-LE-03.01 | Met | [LICENSE](../../LICENSE) and the `LICENSES` directory. |
| OSPS-LE-03.02 | Met | `tools/check_distribution_licences.py` refuses a built distribution without its licence files. |

### Quality

| Requirement | Status | Evidence or gap |
| --- | --- | --- |
| OSPS-QA-01.01 | Met | `https://github.com/anulum/fluctara` is public. |
| OSPS-QA-01.02 | Met | The public Git history. |
| OSPS-QA-02.01 | Met | [pyproject.toml](../../pyproject.toml), `pylock.toml` and `Cargo.lock`. |
| OSPS-QA-02.02 | Met | No release ships compiled files yet; the packaging workflow binds the [SBOMs](sbom/README.md) to any that will. |
| OSPS-QA-03.01 | Met | `required-gate` is required; landing on `main` is the documented manual bypass. |
| OSPS-QA-04.01 | Met | Listed above. |
| OSPS-QA-04.02 | Met | The web repository runs the same classes of security, licence, type and test checks. |
| OSPS-QA-05.01 | Not met | Two generated WebAssembly engines are tracked under `src/fluctara/static/wasm`. |
| OSPS-QA-05.02 | Met | Both engines rebuild byte for byte from the recorded [recipe](../manual/api/closedloop.md); the ONNX fixtures are generated by a tracked script. |
| OSPS-QA-06.01 | Not met | Local checks run before a commit lands, but the hosted test suite runs after it. |
| OSPS-QA-06.02 | Met | [CONTRIBUTING.md](../../CONTRIBUTING.md), running tests. |
| OSPS-QA-06.03 | Met | [CONTRIBUTING.md](../../CONTRIBUTING.md), running tests. |
| OSPS-QA-07.01 | Not met | The project has one maintainer, so no second person can approve a change. |

### Security assessment

| Requirement | Status | Evidence or gap |
| --- | --- | --- |
| OSPS-SA-01.01 | Met | [ARCHITECTURE.md](../../ARCHITECTURE.md) and the [data flow](data-flow.md). |
| OSPS-SA-02.01 | Met | The API reference in the [manual](../manual/index.md). |
| OSPS-SA-03.01 | Met | The [threat model](threat-model.md) starts with an open risk register. |
| OSPS-SA-03.02 | Met | The [threat model](threat-model.md) covers adversaries, assets and controls. |

### Vulnerability management

| Requirement | Status | Evidence or gap |
| --- | --- | --- |
| OSPS-VM-01.01 | Met | [SECURITY.md](../../SECURITY.md) states response times. |
| OSPS-VM-03.01 | Met | E-mail and GitHub private vulnerability reporting. |
| OSPS-VM-04.01 | Partial | Advisories would be published on GitHub; none has been published so far. |
| OSPS-VM-04.02 | Partial | The release tools write a CSAF VEX file for each advisory; the accepted OSV exceptions have reasons but no VEX entry. |
| OSPS-VM-05.01 | Partial | [SECURITY.md](../../SECURITY.md) sets the threshold for vulnerabilities and Rust licences; Python licences have no automatic check. |
| OSPS-VM-05.02 | Met | [SECURITY.md](../../SECURITY.md), dependency and code findings. |
| OSPS-VM-05.03 | Met | `pip-audit`, `cargo audit`, OSV-Scanner and `cargo deny` fail CI. |
| OSPS-VM-06.01 | Met | [SECURITY.md](../../SECURITY.md), dependency and code findings. |
| OSPS-VM-06.02 | Met | Bandit fails CI from medium severity, and every Clippy warning and Ruff finding fails it. |

The record is reviewed when a release is cut and when the baseline publishes a new release.
