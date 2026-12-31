<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Mail provider lock
-->

# Fixed (2026-12-31 — Mail provider lock)

- Mail provider teardown, shutdown cleanup, and transport creation now share the
  module lock with store and service lookups, and unbind cached handles before
  closing SQLite connections.
