<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — BLE decimal sensor words
-->

# Fixed (2026-12-28 — BLE decimal sensor words)

- Decode signed mantissas and exponents correctly when BLE SIG and
  Cosinuss readings come from unsigned integer arrays. Both decoders
  reject booleans and non-integer inputs with their profile errors.
