<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Breathing session consent
-->

# Fixed (2026-12-20 — Breathing session consent)

- A withdrawal on another worker now removes earlier heart scores from
  subsequent breathing session responses and socket updates. Renewing consent
  starts a fresh beat window. A decision that changes during scoring prevents
  the server from returning the old score. Pacing continues without heart data.
