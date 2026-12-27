<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Sensor fusion rounding
-->

# Fixed (2026-12-27 — Sensor fusion rounding)

- Add weights in input order and round exact half steps away from zero
  in Python sensor fusion. This matches the native engine for the fused
  value, confidence and device agreement.
