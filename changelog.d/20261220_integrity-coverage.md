<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Backup integrity and export evidence
-->

# Fixed (2026-12-20 — backup integrity and export evidence)

- Validate the SQLite snapshot before replacing a restore target. Recheck
  staged databases after each rehearsal command to catch invalid stored rows.
- Preserve competing evidence files and close temporary file descriptors even
  when JSON publication fails. Include export conflicts and missing native
  audio support in coverage measurements.
