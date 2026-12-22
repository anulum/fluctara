<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Changelog fragment
-->

# Security (2026-12-22 — Semgrep scan of the sources)

- CI scans the Python, JavaScript and shell sources with the public Semgrep rule packs. A
  finding fails the run unless `tools/semgrep_reviewed.json` lists it with the reason why it
  is safe.
- The session, MFA, passkey and account stores use fixed SQL statements where they had
  assembled them from column names.
