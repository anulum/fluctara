<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — fNIRS mapping and the v3 clinical statistics under the biometric choice
-->

# Changed (2026-12-17 — fNIRS mapping and the v3 clinical statistics under the biometric choice)

- `POST /api/v1/fnirs/mapping/activation` and `POST /api/v1/fnirs/mapping/heatmap`
  map supplied values that may be brain readings, so they now require the
  caller's `PUR-BIOMETRIC` choice and answer 403 `privacy_choice_required`
  without it (owner decision 2026-12-16). Their `GET` forms map a fixed example
  and stay open.
- `POST /api/v3/clinical/statistics/effect-size`, `/t-test` and
  `/responder-rate` require the same choice, like their
  `/api/v1/clinicalvalidation/statistics/*` twins. Nothing these routes receive
  is stored.
