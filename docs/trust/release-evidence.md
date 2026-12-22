<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Release evidence
-->

# Release evidence

## Verify the release first

Use the release tools in the backend development environment with Python 3.14 and the test dependencies.
Work outside the checkout for all inputs and outputs. Set `SOURCE` to the absolute path of the clean
tagged checkout, `RELEASE` to the verified download directory and `TAG` to the stable version tag including `v`.

- For `PRODUCT=api`, follow [the verification commands](../../CONTRIBUTING.md) for both source distributions,
  the application wheel and twelve native wheels. Check the [Python and Rust inventories](sbom/README.md).
- For `PRODUCT=web`, follow the web repository's `docs/operations/WEB_RESILIENCE_RUNBOOK.md` for the static archive.
  Run `pnpm runtime-sbom` in the matching web checkout to compare its inventory to the production lockfile.

Verify the signatures and attestations against the approved tag and commit before accepting either manifest.
The offline tool compares file digests and package identities. It cannot authenticate the download.
Earlier workflows that omitted `SBOM.sha256` require their original verification procedure.

## Record publication and support

Use the actual release publication time in UTC with whole seconds (`YYYY-MM-DDTHH:MM:SSZ`).
Set `OUT` to a fresh absolute directory. Run the commands in the backend repository.

```bash
set -euo pipefail
mkdir "${OUT:?}"
python -m tools.release_lifecycle "${PRODUCT:?}" "${TAG:?}" "${PUBLISHED:?}" "$OUT/lifecycle.json"
```

For a confirmed replacement, append `--replacement "$PREVIOUS_TAG" "$SUPPORT_ENDED" "$ANNOUNCED"`
to the lifecycle command in a new directory. Supply the previous deployment tag, the effective end of
support and its public announcement time, in that order. Keep the publication-only record until all three
facts are available. A tag time or a later health check cannot establish the actual cutover.
The [CLE declaration](https://tc54.org/schemas/cle/cle-1.0.0.schema.json) records a single release
and the support transition it completed. Retain older declarations separately.

## Select public records

For an explicitly empty publication set, run the following command. This records no assessment of impact.

```bash
python -m tools.release_evidence "$PRODUCT" "$TAG" "${SOURCE:?}" "${RELEASE:?}" \
  "$OUT/lifecycle.json" "$OUT/evidence.zip" --no-public-advisories
```

When publishing reviewed documents, replace `--no-public-advisories` with
`--schemas "$SCHEMAS" --pair "$ADVISORY" "$VEX"`. Repeat `--pair` for each additional advisory.
Stage these exact schema files in `SCHEMAS` before going offline. The command checks each SHA-256 digest.

- [csaf.json](https://docs.oasis-open.org/csaf/csaf/v2.1/schema/csaf.json)
  `72fcadc3e1a4dc48a7c6dcca8840e38fa3bceb7e3aba00c7ac2254f6e24659e7`
- [cvss.json](https://www.first.org/cvss/cvss-v4.0.json)
  `04040e0917f5b9162e529ca9cac8d69e42ec80b0cd2e2cdcbc004fe391f8c92c`
- [ssvc.json](https://certcc.github.io/SSVC/data/schema/v2/SelectionList_2_0_0.schema.json)
  `9f2a50c447d7b02cdc4f402e087dbf250165e1ad2b34bb4752b0d6a354924ee4`

The release profile accepts final, TLP CLEAR CSAF 2.1 security advisories and VEX documents.
Use a single full product name with the exact versioned application package URL.
Each CVE must have the same single status in both documents and appear in only one pair.
Use one CVSS v4.0 and one SSVC v2 metric per advisory entry for that product.
Reviewers remain responsible for the assessment, scoring, justification, disclosure approval and
[CSAF conformance](https://docs.oasis-open.org/csaf/csaf/v2.1/csaf-v2.1.html) beyond schema and profile checks.

## Check the archive

```bash
unzip -q "$OUT/evidence.zip" -d "$OUT/check"
(cd "$OUT/check" && sha256sum --strict --check SHA256SUMS)
cmp "$OUT/check/release/SHA256SUMS" "$RELEASE/SHA256SUMS"
cmp "$OUT/check/release/SBOM.sha256" "$RELEASE/SBOM.sha256"
(cd "$OUT/check/source" && sha256sum --strict --check ../release/SBOM.sha256)
```

The archive is an [RO-Crate 1.3](https://www.researchobject.org/ro-crate/specification/1.3/). Its
`ro-crate-metadata.json` names the release, the licence and every file, with a description, the size and
the SHA-256. A research archive can read it without knowing this project. It repeats facts and adds none.

Review `index.json` for the application, package URLs and advisory paths. Compare each included document
with its approved original. Retain the release signatures and provenance alongside the archive.
The ZIP has its own internal checksums. Signing and publication of the ZIP require separate authorization.
