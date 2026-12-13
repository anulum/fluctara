<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Lesson progress
-->

# Fixed (2026-12-13 — Lesson progress)

- The V1 education API counts each lesson once. Retrying preserves the
  original completion time and any existing grade unless a new score is
  supplied. The old `intro` ID maps to `intro_brainwaves`.
- Completing a missing lesson returns 404. Non-finite scores and values
  outside the inclusive range from 0 to 1 return 422.
- Python callers receive independent lesson copies and immutable progress
  records. Invalid completions raise `KeyError` for missing lessons or
  `ValueError` for invalid scores before any record changes.
