<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Payments on PostgreSQL
-->

# Fixed (2026-12-27 — payments on PostgreSQL)

- A server on PostgreSQL could not store any payment, because the column for the
  order of the messages was too narrow. The migration `e0f1a2b3c4d5` widens it.
  Servers on SQLite were not affected.
