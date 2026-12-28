<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Interrupted Bluetooth connections
-->

# Fixed (2026-12-28 — Interrupted Bluetooth connections)

- Ask the Bluetooth LE client to disconnect if setup fails or is cancelled.
  The link may already be open while the client is still discovering services.
