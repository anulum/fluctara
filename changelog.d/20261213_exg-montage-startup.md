<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Device routers defer the device stack again
-->

# Fixed (2026-12-13 — Device routers defer the device stack again)

- Importing the device HTTP and WebSocket routers no longer loads the device
  catalogue, the orchestrator and the BrainFlow adapter at server start. The
  BrainFlow ExG montage request models moved to `fluctara.contracts.exg_montage`;
  `fluctara.devices.exg_montage` still exports them and keeps the function that
  applies a montage. The two startup tests that guard deferred device imports
  pass again.
