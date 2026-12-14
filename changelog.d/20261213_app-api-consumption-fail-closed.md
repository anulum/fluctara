<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Fail-closed app API consumption snapshot check
-->

# Changed (2026-12-13 — Fail-closed app API consumption snapshot check)

- `tools/check_app_api_consumption.py` now fails closed with exit status `1`
  and writes a diagnostic to standard error when the sibling `fluctara-app`
  checkout or its `config/api-consumption.json` snapshot is absent, rather than
  printing a notice and exiting `0`. Both check mode and `--update` fail closed
  without modifying the local copy; callers with the sibling repository at a
  different path pass `--app-root`.
- Updated the API surface ledger manual and Sphinx reference pages alongside
  unit tests to document and enforce the fail-closed contract.
