<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Test order diagnostics
-->

# Added (2026-12-30 — test order diagnostics)

- Run pytest with `-p tests.module_state` to see which test file left
  changes in Fluctara globals after teardown. The report lists names
  and keeps the original test result.
