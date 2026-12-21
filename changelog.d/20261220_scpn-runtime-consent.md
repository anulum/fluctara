<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — SCPN runtime consent
-->

# Fixed (2026-12-20 — SCPN runtime consent)

- A running Kuramoto solver now checks consent changes made on another worker.
- A stale programme stops returning results, even after permission is granted
  again. The same protection applies to sensors added after compilation.
