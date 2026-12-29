<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Release signatures in a workflow of their own
-->

# Changed (2026-12-29 — release provenance)

- The job that attests a release does only that. It takes the compared files, checks their digests and writes the provenance. The Sigstore signatures moved to the separate workflow `release-signatures.yml`, which has no permission to attest. A verification of the signatures names that workflow; the guide says which name the releases up to 0.5.0 carry.
