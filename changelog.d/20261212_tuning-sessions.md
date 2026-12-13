<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Tuning sessions
-->

# Changed (2026-12-12 — Tuning sessions)

- Keep only the latest settings and adjustment count during protocol tuning.
  Discard raw readings after scoring and enforce the 20-session limit across
  concurrent starts for the same account.
- Compute the profile mean from the latest 500 ratings. Reject booleans
  and oversized integers in protocol settings with HTTP 400.
