<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Bluetooth LE discovery and connection ownership
-->

# Fixed (2026-12-28 — Bluetooth LE discovery and connection ownership)

- Read signal strength and missing device names from Bluetooth LE
  advertisements. Apply the requested service UUID alongside the name
  filter and support snapshots from a running Bleak scanner. Accept the
  service numbers used by the existing Bluetooth profiles.
- Keep one active client per transport. Reject a concurrent connection
  and release the link if setup fails or is cancelled during service discovery.
