<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Tests that do not depend on the day
-->

# Fixed (2026-12-27 — tests that would have failed from a fixed day on)

- The test suite no longer fails from March 2027 because a requested week lies
  more than a year in the past, or from 30 July 2027 because example evidence
  has expired. The dates follow the day of the run, and the limits themselves
  have tests of their own.
