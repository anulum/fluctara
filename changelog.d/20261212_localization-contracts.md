<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Accessibility profiles
-->

# Changed (2026-12-12 — Accessibility profiles)

- Validate accessibility profile updates before saving them. Invalid
  modes and malformed preferences now return 422 without changing the
  profile. Valid partial updates preserve unrelated preferences.
