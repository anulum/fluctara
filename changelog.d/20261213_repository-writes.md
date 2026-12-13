<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Repository transaction checks
-->

# Fixed (2026-12-13 — Repository transaction checks)

- The Python repository rejects invalid insert and update targets before
  committing unrelated changes. A failed lookup during deletion now rolls
  back the transaction so callers can reuse the session.
- `BaseRepository.list_all` accepts integer limits from 1 to 200 and
  nonnegative signed 64-bit offsets. Invalid pages raise `ValueError`.
  The default page still contains up to 100 rows in descending ID order.
