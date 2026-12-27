<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Tests that a busy computer does not fail
-->

# Changed (2026-12-27 — tests that a busy computer does not fail)

- The performance budgets of the test suite are compared with processor time
  instead of the time that passes. Their values are unchanged. The budget of a
  request also requires that the server waits for no other service meanwhile.
- A wait inside a test only stops a test that hangs: up to two minutes, and up
  to five for another program that has to start.
