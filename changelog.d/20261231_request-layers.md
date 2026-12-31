<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Lighter request layers
-->

# Changed (2026-12-31 — Lighter request layers)

- Eight layers around every request (trace, request id, access log, sign-in, daily
  quota, input check, security headers and the optional tracing) pass it on
  directly. Each of them opened a task and a message queue for every request
  before. Answers, headers and log lines are the same.
