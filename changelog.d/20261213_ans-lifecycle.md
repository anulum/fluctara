<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — ANS session completion
-->

# Fixed (2026-12-13 — ANS session completion)

- ANS sessions retain their first completion time and final readings across
  repeated end and advance requests. Updates after completion or with an
  earlier elapsed time return HTTP 409. Send elapsed seconds as a JSON
  number. Booleans and numeric strings now return HTTP 422.
