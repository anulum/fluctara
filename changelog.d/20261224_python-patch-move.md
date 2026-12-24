<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Patch releases of Python on the host
-->

# Fixed (2026-12-24 — patch releases of Python on the host)

- `FLUCTARA_MOVE_PYTHON=1` moves the production host to a newer patch release of
  Python too. The update compared only the version series, so a host on 3.14.10
  stayed there and missed the security fixes of 3.14.11.
- A release that installs on an older patch release than the one it names says so
  at its end.
