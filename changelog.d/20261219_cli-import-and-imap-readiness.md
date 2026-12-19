<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — CLI module discovery and IMAP intake
-->

# Fixed (2026-12-19 — CLI module discovery and IMAP intake)

- Importing the CLI entry module during store discovery no longer parses the
  caller's arguments or exits the process.
- IMAP intake requires a readiness report for the configured host and port.
  Regenerate older reports with `ops mail-readiness` before polling. For a
  custom server, set `FLUCTARA_IMAP_HOST` and `FLUCTARA_IMAP_PORT` to match
  the probe. The default remains `mail.webhouse.sk:993`.
