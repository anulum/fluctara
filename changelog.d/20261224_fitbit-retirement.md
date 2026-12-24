<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Fitbit Web API retirement
-->

# Fixed (2026-12-24 — Fitbit Web API retirement)

- Fitbit sign-in, data reads and connector binding now stop locally.
  [Google retired the Fitbit Web API and Fitbit OAuth on 2026-11-02](https://developers.google.com/health/about).
  The device catalogue and sensory map mark Google Health access as pending.
  The Python client retains its public names without loading credentials.
