<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Changelog fragment: moving the production host to a newer Python
-->

# Changed (2026-12-22 — Moving the host to a newer Python)

- A release that needs a newer Python builds its environment beside the running
  service. Set `FLUCTARA_MOVE_PYTHON=1` to ask for it. The old environment stays
  for a rollback.
- The production CPython is installed in `/opt/fluctara/python`. The earlier
  guide placed it under `/home`, which the systemd units hide from the service.
