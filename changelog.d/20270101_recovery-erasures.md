<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Recovery checks after account erasure
-->

# Fixed (2027-01-01 — deletions after a backup)

- Recovery drills now check the restored records against the current SQLite
  rights journal supplied with `--rights-journal`. An older backup that
  still contains an erased account can no longer pass on the strength of
  its own empty deletion list. Missing evidence fails the drill.
- PostgreSQL recovery now passes the database name and connection options
  separately to the native clients. It refuses inherited libpq defaults and
  multiple endpoints so the check and restore use the same server. The drill
  checks for existing tables before restoring an archive in a single transaction.
