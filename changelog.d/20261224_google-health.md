<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Google Health
-->

# Added (2026-12-24 — Google Health)

- The wellness tracker API can link a Google Health account, import seven
  types of readings under a source consent and disconnect the account.
  Operators need an approved Google web client and encrypted storage.
  Signed change notifications flag late readings for the next sync.
  Heart rate uses complete UTC hours. Sync preserves local deletions,
  counts skipped readings and limits Google imports to 40,000 entries.
  Late uploads can correct an hourly mean, a weight reading or the times
  of a sleep session in place under the original permission.
