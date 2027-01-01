<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Biometric monitoring
-->

# Fixed (2027-01-01 — monitor privacy choices)

- Pausing biometric processing or letting permission expire now blocks
  the monitor's session details, baseline, alert acknowledgements and
  session summaries. If permission ends during a request, the monitor
  responds with 403 and discards the pending change. Granting permission
  again after withdrawal cannot restore old readings. The monitor asks
  browsers to discard replies.
