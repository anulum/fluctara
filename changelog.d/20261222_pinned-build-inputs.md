<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Pinned build and setup inputs
-->

# Security (2026-12-22 — Pinned build and setup inputs)

- The container image names its Python and Rust base images by digest and
  installs maturin from the hash-locked list. Dependabot proposes newer digests
  each week.
- `deploy/setup.sh` downloads one version of the Rust installer and runs it only
  when its SHA-256 matches. It used to run the script of the day from the
  network.
