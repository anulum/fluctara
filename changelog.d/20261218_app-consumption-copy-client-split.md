<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — The server's copy of the app's consumption snapshot follows the app's client split
-->

# Changed (2026-12-18 — the server's copy of the app's consumption snapshot follows the app's client split)

- `src/fluctara/api/v1/app_api_consumption.json` is copied again from the app's
  `config/api-consumption.json` at each step of the app's backend client split. That split
  moved the client out of `src/lib/api.ts` into one module per domain under
  `src/lib/api-client/`. The copies were taken at app commits `d118e23`, `bf9bec0` and
  `ed79315`, and at `be689e1`, which gave the context readiness evaluation its own module.
  `surface_ledger.py` records `be689e12d37dae63c8baf3ff0a2e12494c3a358d`. Each operation is now
  attributed to its domain module. No operation or method was added or removed.
