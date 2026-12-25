<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Time of the first download of a purchased file
-->

# Added (2026-12-25 — time of the first download)

- **Purchases.** The time at which each purchased file is first downloaded is
  stored once and shown to the buyer beside the file. The terms of sale
  already said that this can be seen, but nothing recorded it. An opened
  purchase page, a prepared address and a refused range do not count. With an
  object store, which reports no transfer, the first prepared address counts.
- **Database.** The update runs the new migration `c8d9e0f1a2b3`. Files that
  were downloaded before it keep an empty time.
