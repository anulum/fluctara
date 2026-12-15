<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Mail readiness probes require TLS 1.2
-->

# Changed (2026-12-15 — mail readiness probes require TLS 1.2)

- The SMTP and IMAP readiness probes set TLS 1.2 as the lowest protocol version
  they accept, instead of relying on the interpreter default.
