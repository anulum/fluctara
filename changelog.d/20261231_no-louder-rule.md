<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — No rule makes playback louder
-->

# Removed (2026-12-31 — No rule makes playback louder)

- The closed loop no longer lists the default rule `no_response_boost`. It was to
  raise the amplitude when a session had little effect. It read a value that no
  signature carries, so it never fired. No default rule changes the amplitude.
