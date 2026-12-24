<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — 3D density generation
-->

# Changed (2026-12-24 — 3D density generation)

- Reduce temporary storage for smoothing the 3D skin from three volume
  allocations to one 72 KiB plane. Keep all four texture channels intact.
