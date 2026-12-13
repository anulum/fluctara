<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Mobile quick timer
-->

# Fixed (2026-12-13 — Mobile quick timer)

- Open `/static/mobile/index.html` once online to cache the quick timer
  and its three presets. The worker leaves account and API data uncached.
- Mobile PWA registration now stores devices and tokens in the owner's
  mobile registry. Repeat registration replaces the token and omitting it
  clears it. Use `ios`, `android` or `web`, a device ID of up to 256
  characters and an optional token of up to 4096 characters. Invalid
  requests return 422. The configuration reports push and haptics as
  unavailable.
