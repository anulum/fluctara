<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Service startup
-->

# Changed (2026-12-24 — device transport loading)

- Reading the device catalogue at service startup no longer loads the
  BrainFlow and LSL adapters. Device and session WebSockets initialise
  their managers in worker threads on first use.
