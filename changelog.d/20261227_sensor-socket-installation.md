<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Sensor socket checks
-->

# Changed (2026-12-27 — Sensor socket checks)

- Tests now keep an EEG stream open while a second account
  encounters an incomplete engine installation. Both the device and
  closed-loop sockets must report the error, stay connected and leave the
  first account's projector unchanged.
  A separate check confirms that both sockets stop showing the
  previous session's readings when the account changes sessions.
