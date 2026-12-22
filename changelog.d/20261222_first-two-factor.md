<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Changelog fragment
-->

# Fixed (2026-12-22 — first two-factor set-up)

- Two-factor sign-in can be turned on in a new installation before anyone has used a passkey there. The
  request failed with status 500, because it needs a table that only the passkey routes created.
