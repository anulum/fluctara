<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Data collection
-->

# Fixed (2026-12-13 — Data collection)

- The bundled Data & GDPR panel now loads consents, exports JSON and
  deletes collection records for the signed-in account. It explains
  which consent proofs remain and clears the form after deletion.
- Send scores as JSON numbers and ratings as integers. Quoted numbers,
  boolean scores or ratings and non-finite readings now return 422.
  The panel rejects fractional ratings instead of truncating them.
