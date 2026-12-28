<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Sensory volume preparation
-->

# Changed (2026-12-27 — 3D volume preparation)

- Skip empty space when smoothing the skin and reuse distances within each
  cross section. The viewer prepares the same skin, airway, circulation
  and nerve layers with smaller temporary buffers.
  The atlas sync command also checks the density file in Devices.
