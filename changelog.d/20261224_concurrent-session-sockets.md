<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Session withdrawal
-->

# Fixed (2026-12-24 — concurrent session sockets)

- Session commands run in worker threads so a device connection or weather
  request can finish without holding up other WebSockets. Each socket keeps
  its reply order. A second start for the same account is refused while
  the first is in progress.
