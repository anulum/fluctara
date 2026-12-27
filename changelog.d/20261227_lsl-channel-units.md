<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — LSL channel units
-->

# Changed (2026-12-27 — LSL channel units)

- The LSL reader handles channel selection and unit conversion separately.
  Mixed streams keep their channel order and scale factors. When a unit
  belongs to another physical dimension, the reader keeps the raw values
  and adds a warning to the affected channel.
