<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Rust component lists follow the manifests
-->

# Fixed (2026-12-24 — Rust component lists)

- Seven of the twenty published component lists of the Rust workspace missed a
  dependency that a later manifest change had added. The lists are generated
  again, and the check now compares them with every crate's manifest.
