<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Safety-module mutation testing and ratchet
-->

# Added (2026-12-14 — Safety-module mutation testing and ratchet)

- Expanded scheduled mutation testing to cover the Python safety flight-recorder module (`src/fluctara/safety/flight_recorder.py`, 189/207 viable Python mutants caught alongside `embed/contract.py`) and the Rust physiological safety supervisor (`fluctara-closedloop/src/safety_supervisor/mod.rs`, 87/154 viable Rust safety mutants caught).
- Extended `tools/mutation_ratchet.py` and `tools/mutation_baseline.json` to fail closed on `safety_rust` regressions or missing reports, wired the supervisor mutation step into `.github/workflows/defensive-testing.yml`, and added full-coverage unit suites for the ratchet and daemon-free flight-chain verification.
