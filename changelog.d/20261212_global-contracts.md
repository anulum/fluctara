<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Regional settings
-->

# Changed (2026-12-12 — Regional settings)

- Region updates now enforce the same display name length as registration
  (1 to 200 characters). An invalid name returns HTTP 422 and leaves all
  settings unchanged. A null name keeps the current name.
