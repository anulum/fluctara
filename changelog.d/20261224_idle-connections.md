<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Idle connections
-->

# Fixed (2026-12-24 — idle connections behind a proxy)

- The start commands of the service and the container keep idle connections for
  130 seconds. The former limit of five seconds was shorter than the two minutes
  of the Caddy proxy, so a POST could meet a connection that was just closing and
  end with status 502.
