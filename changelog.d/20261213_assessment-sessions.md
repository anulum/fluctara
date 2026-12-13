<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Chakra assessment sessions
-->

# Fixed (2026-12-13 — Chakra assessment sessions)

- Closing an assessment preserves the first result. Later log entries and
  repeated completion requests return HTTP 409. Withdrawing biometric
  consent still clears readings from completed sessions.
- Invalid frequencies, durations, chakra numbers and malformed layer
  lists now return HTTP 422 before storage. Send biofeedback readings
  as finite JSON numbers.
