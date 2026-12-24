<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — WebXR sessions
-->

# Fixed (2026-12-24 — WebXR sessions)

- Stopping a WebXR session now freezes its counters and duration. A restart
  or a late sample returns HTTP 409. Retrying a start before stop or repeating
  a stop preserves the original timestamps.
