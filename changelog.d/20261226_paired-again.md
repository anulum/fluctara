<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Readings after pairing a sensor again
-->

# Fixed (2026-12-26 — Readings after pairing a sensor again)

- A sensor that is unplugged and paired again shows its readings again also
  when more than two seconds lie between. Until now the server refused every
  later reading until a closed-loop session was started. During a session a
  gap of that length still stops its commands until the next start.
