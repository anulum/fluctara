<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — SSGF preview integrity
-->

# Fixed (2026-12-13 — SSGF preview integrity)

- The V3 SSGF preview preserves the last valid state after rejected commands.
  Single steps advance the phase even at the largest unsigned 64-bit seed.
  Clients must send JSON numbers and booleans of the documented types.
  Unknown fields, seeds outside the unsigned 64-bit range and blank decoder
  names or names longer than 64 characters after trimming now return HTTP 422.
