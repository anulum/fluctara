<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — FAIR4RS principles mapping
-->

# FAIR4RS principles mapping

This maps each FAIR Principles for Research Software (FAIR4RS, version 1.0, Research Data
Alliance, 2022) to what the backend repository does today. Each row states its status;
a gap or a partial row is not counted as met. Two gaps wait on owner decisions: a persistent identifier minted
per release and an independent archive.

| Principle | Status | Evidence or gap |
| --- | --- | --- |
| F1. Globally unique and persistent identifier | Gap | No DOI or SWHID is minted yet; the repository URL `https://github.com/anulum/fluctara` is unique but not persistent. Waits on the DOI and Software Heritage decisions. |
| F1.1. Components have distinct identifiers | Met | The Python package `fluctara`, the native engine `fluctara-python` and each Rust crate `fluctara-*` carry their own names in `pyproject.toml`, `fluctara-rs/crates/fluctara-python/pyproject.toml` and each `Cargo.toml`. |
| F1.2. Versions have distinct identifiers | Met | Semantic versions in `pyproject.toml`, `codemeta.json` and `CITATION.cff`, release tags `v*`, and the release history in `CHANGELOG.md`. |
| F2. Rich metadata | Met | `codemeta.json` (CodeMeta 2.0), `CITATION.cff` (CFF 1.2.0) and the core metadata in `pyproject.toml`: description, authors, keywords, languages, requirements, licence, repository and issue tracker. |
| F3. Metadata include the software's identifier | Partial | `codemeta.json` and `CITATION.cff` name the repository URL, version and name; a persistent identifier will be added with F1. |
| F4. Metadata are FAIR, searchable and indexable | Partial | The metadata files are machine-readable and public in the repository; no package index or archive indexes them yet (PyPI and DOI decisions). |
| A1. Retrievable by identifier over a standard protocol | Met | Source is retrievable over HTTPS and Git from the public repository. |
| A1.1. Open, free, universally implementable protocol | Met | HTTPS and the Git protocol. |
| A1.2. Authentication and authorisation where needed | Met | Not needed for retrieval: the repository is public; contribution goes through the host's authentication. |
| A2. Metadata accessible when the software is not | Gap | No independent archive holds the metadata. Waits on the DOI and Software Heritage decisions. |
| I1. Reads, writes and exchanges data by community standards | Met | BIDS research exports (`src/fluctara/research/bids_export.py`), EDF and WFDB replay readers (`src/fluctara/replay/`), Lab Streaming Layer input, OpenAPI 3.1 for the HTTP API, 58 JSON Schemas in `schemas/`, and CycloneDX SBOMs in `docs/trust/sbom/`. |
| I2. Qualified references to other objects | Met | Third-party data carries its source DOIs and URLs ([data card](data-card-sensory-anatomy.md)); `REUSE.toml` records the copyright and licence of every file. |
| R1. Plurality of accurate and relevant attributes | Met | `README.md`, the product manual under `docs/manual/`, `VALIDATION.md` and the [claim registry](claim-registry.md), which ties each public claim to the command that verifies it. |
| R1.1. Clear and accessible licence | Met | `AGPL-3.0-or-later` with a commercial licence option, declared as a PEP 639 expression and checked in every built distribution; REUSE-compliant per-file licensing checked by `reuse lint` in CI. |
| R1.2. Detailed provenance | Met | Commit history with attribution trailers checked by the commit-message hook, the [provenance](provenance.md) and [release evidence](release-evidence.md) records, digest-pinned WebAssembly provenance (`src/fluctara/static/wasm/PROVENANCE.json`) and digest-pinned data builders. |
| R2. Qualified references to other software | Met | Hash-pinned requirement locks, `Cargo.lock`, PEP 751 `pylock` profiles and CycloneDX SBOMs list every dependency and version. |
| R3. Meets domain-relevant community standards | Met | Conventional Commits, REUSE, OpenAPI, CodeMeta, CFF, SPDX licence expressions, PEP 639 and PEP 751, each checked by a CI job or a test. |

The mapping is reviewed when a release is cut and whenever a row's evidence changes.
