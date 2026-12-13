<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Sensorics golden vector parity and drift guard
-->

# Added (2026-12-13 — Sensorics golden vector parity and drift guard)

- Added `fluctara.devices.golden_parity` to derive the T8 ocular, sEMG,
  Movella DOT, RIP, capnography, local BCG, greenTEG CORE and Cosinuss
  thermal/BLE golden fixtures and refusal checks directly from the backend
  device profiles and parsers.
- Added `tests/unit/test_sensorics_golden_drift.py` to fail backend CI on
  any parser, profile, constant or refusal drift and to verify read-only
  byte parity with sibling `fluctara-app` golden fixtures when present.
