<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Size of a federated release
-->

# Fixed (2026-12-31 — Size of a federated release)

- `POST /api/v1/federated/aggregate` takes at most 1,000 updates that name at
  most 1,000 different parameters together. More is refused with 422.
