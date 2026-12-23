<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Choice checked again before three stores keep a reading
-->

# Fixed (2026-12-23 — choice checked again before outcomes, analytics and clinical sessions)

- Readings of a study outcome, of a session recorded for analytics and of a
  clinical session check the biometric choice again just before they are
  stored. A withdrawal in between could leave the reading in the database,
  also when the choice was given again meanwhile. The server now answers
  `403` with the reason `withdrawn` or `choice_changed`.
- The erasure after a withdrawal waits for an outcome or a session that is
  being stored, and clears it too.
