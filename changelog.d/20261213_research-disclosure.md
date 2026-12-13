<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Research export privacy
-->

# Fixed (2026-12-13 — Research export privacy)

- Research ZIP metadata and Python export results now report
  `participant_filter_applied` instead of exposing the selected IDs.
  The filter excludes rows naming anyone outside the selection and
  rejects blank choices. Numeric ID zero now receives a pseudonym.
