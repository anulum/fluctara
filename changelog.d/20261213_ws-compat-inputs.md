<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — WebSocket compatibility
-->

# Fixed (2026-12-13 — WebSocket compatibility)

- Legacy sockets reject malformed actions and non-finite numbers without
  closing the connection or saving invalid settings.
- Send coherence and stress index as numbers from 0 to 1. An invalid
  reading leaves the whole sample unchanged, including on reconnect.
- Audio playback no longer converts booleans or fractions to chakra IDs.
