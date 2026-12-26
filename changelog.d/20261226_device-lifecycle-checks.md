<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Device lifecycle checks
-->

# Fixed (2026-12-26 — Device lifecycle checks)

- Verify that unsupported devices never construct a transport and a late
  loss does not disconnect the serial adapter twice. Exercise owner isolation
  and withdrawal through connected streams and a listener race with real queues.
