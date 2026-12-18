<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — The command line is organised by area
-->

# Changed (2026-12-18 — the command line is organised by area)

- `fluctara.cli` is now a package. `fluctara ops` has one module per area in
  `fluctara.cli.ops`: SQLite safeguards, disaster recovery, audio routing, the evidence
  store, mail and stored-data maintenance. Each area registers its own subcommands and
  handlers. `generate` and `calibrate` live in `fluctara.cli.session`, `conformance` and
  `edge-sync` in `fluctara.cli.replay`, and the artefact writer in
  `fluctara.cli.artefacts`.
- Every command, option, default and help text is unchanged, and so is
  `python -m fluctara.cli`. An ops command now imports only its own area's operations
  modules; the shared error handling still imports the SQLAlchemy, SQLite backup, safety
  gate, evidence-store and PHI seal error types for every ops command.
