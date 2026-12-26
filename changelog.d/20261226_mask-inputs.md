<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — CT mask comparison
-->

# Fixed (2026-12-26 — CT mask comparison)

- The offline comparison command rejects two paths to the same mask file
  and warns when an organ has identical voxels in separate files. Use
  `--require-distinct-masks` to reject exact matches.
- Mask read failures and surface map creation errors no longer print
  filesystem exception messages containing participant paths.
