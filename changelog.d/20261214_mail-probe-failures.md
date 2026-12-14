<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Mail readiness probe reports connection failures
-->

# Fixed (2026-12-14 — mail readiness probe reports connection failures)

- The SMTP and IMAP readiness probes report a refused, reset or timed-out
  connection, and a failed SMTP write, as a readiness finding. They raised
  the socket error itself, which ended the whole readiness run.
