<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — python-dotenv 1.2.5
-->

# Security (2026-12-26 — python-dotenv 1.2.5)

- python-dotenv 1.2.5 repairs CVE-2026-142609 (GHSA-3f4c-pq79-c39p). The
  command `dotenv list --format=shell` printed names of variables without
  escaping them. Fluctara does not call that command.
