<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Scheduled Rust coverage run
-->

# Fixed (2026-12-25 — scheduled Rust coverage run)

- The scheduled Rust coverage run is above its floor again. Test modules had
  moved into files of their own, which the tool leaves out of its sum, so the
  share fell although the tests still run. The browser bindings for sensor
  cleaning, harmony, the oscillator solver, tactile output, convolution and the
  loopback measurement now have tests of their own.
- The run prints the measured share and the floor before it compares them.
