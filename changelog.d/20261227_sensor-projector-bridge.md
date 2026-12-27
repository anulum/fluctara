<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Sensor projector settings
-->

# Fixed (2026-12-27 — Sensor projector settings)

- The Python sensor projector now recognises the same mode names
  as the Rust engine. Both `ibi` and `IBI` now calculate phase
  from the intervals between heartbeats. Both projectors reject
  fractional channel numbers and observation indices.
