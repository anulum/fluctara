<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Evidence retention during cutover
-->

# Added (2026-12-12 — Evidence migration)

- An integration test verifies that losing a frame during migration fails the
  cutover, preserves another tenant's data and allows a clean retry.
