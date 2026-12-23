<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Erasure covers requests that were already admitted
-->

# Fixed (2026-12-23 — erasure after a withdrawal covers requests already admitted)

- A request that had passed the check of a privacy choice could store its
  reading after the withdrawal had erased the account's data, and the
  reading stayed. The withdrawal now erases at once, waits for the requests
  and socket messages that were already admitted, and erases what they have
  stored meanwhile. This holds for every store of biometric and cognitive
  data and for device connections, within one server process.
- No reading is admitted while the erasure runs. A request in that moment is
  answered with `403` and the reason `choice_changed`.
- When an admitted request runs for more than ten seconds, the withdrawal is
  recorded, the stored data is erased and the answer is `503`. Repeating the
  request clears what was stored late.
