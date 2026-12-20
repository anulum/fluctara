<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Audio allowance verification
-->

# Fixed (2026-12-20 — audio allowance rollover test)

- The rollover test reserves time for 100 ledger writes before checking refusal
  in the final eight seconds of the window. It verifies the retry delay against
  the actual request interval and keeps the previous receipts after rollover.
