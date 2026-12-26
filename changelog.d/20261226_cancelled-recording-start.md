<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Recording startup cancellation
-->

# Fixed (2026-12-26 — Recording startup cancellation)

- Cancel playback if the device disconnected while a consent check
  was pending. The application reports the cancellation before calling
  the driver and can reopen the recording after a new grant.
