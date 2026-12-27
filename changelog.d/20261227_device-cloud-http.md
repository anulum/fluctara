<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Device cloud clients
-->

# Changed (2026-12-27 — Device cloud clients)

- Terra and the device OAuth clients now share one check for the
  optional HTTP library. You can still load the clients without
  installing it. A network request reports the missing library
  before sending data or renewing a token.
