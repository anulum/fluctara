<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — LSL paired publication
-->

# Fixed (2026-12-27 — LSL paired publication)

- LSL checks both halves of a snapshot before sending either. A rejected
  metric can no longer leave an unmatched stimulus on the other stream.
  Samples outside the declared float32 range and boolean codes are refused.
- Account-scoped outlets require both an owner and a current biometric
  consent check. A refusal closes both streams. A new grant requires an
  explicit reopen. Local sessions without an account can omit both settings.
