<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Restore point of a release
-->

# Fixed (2026-12-22 — Restore point of a release)

- A release now stops the service and its timers before it makes the backup it
  can be restored from. The eight databases were copied one after another
  beside the running service, so a restore could have brought back data that a
  person had erased meanwhile. The API is down from that stop until the new
  release is ready.
- The restore point also holds the session, outcome and profile stores that the
  service creates beside the main database. Earlier release backups did not contain them.
- A trial backup, the installation, the build and the migration rehearsal run
  before the stop. A failure there leaves the old service running.
