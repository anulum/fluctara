<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Privacy job recovery
-->

# Added (2026-12-12 — Privacy job recovery)

- Withdrawing biometric consent now clears only optimiser profiles that
  used session scores. Account erasure counts unrelated profiles separately.
- Integration tests verify export receipts across replay and profile changes,
  concurrent job ownership, recovery after a worker stops mid-export,
  rejection of late writes, retry after a blocked profile write, audit
  history and account-wide processing restrictions.
