<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Isolated SCPN solver loading
-->

# Fixed (2026-12-31 — Isolated SCPN solver loading)

- Loading an external SCPN solver now runs under a lock across the temporary
  import and restores `sys.path` and `sys.modules` on both success and failure,
  preventing concurrent cross-talk and persistent path pollution.
