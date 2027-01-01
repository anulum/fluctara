<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — SQLite backups and database startup
-->

# Fixed (2027-01-01 — Database backups and upgrades)

- SQLite backups now read all files at a common point. If the sources
  stay busy or keep changing during acquisition, the command stops
  before copying the first file.
- Concurrent PostgreSQL startups now take turns upgrading a schema.
  The service leaves missing tables in a versioned database to Alembic.
  Two older upgrades now build indexes concurrently on PostgreSQL and
  check existing indexes on retry. The unique index migration removes
  duplicate rows in batches. Back up first and pause writes to
  `generic_store` during that upgrade.
