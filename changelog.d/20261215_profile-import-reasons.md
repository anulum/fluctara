<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Profile import reasons never echo decoder errors
-->

# Changed (2026-12-15 — profile import reasons never echo decoder errors)

- A profile document that cannot be read is answered with a reason worded by
  the importer: the JSON position, or a fixed sentence when a decoder fails.
  The text of a library exception is no longer returned.
