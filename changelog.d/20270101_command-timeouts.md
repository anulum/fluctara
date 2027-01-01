<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Film and database command time limits
-->

# Fixed (2027-01-01 — Stalled film and database commands)

- Channel films now stop a stalled master, upload, PNG or inspection
  command after 15 minutes. Each SQLite migration rehearsal or smoke
  check can run for up to an hour. A timeout stops the rehearsal before
  the next command runs.
