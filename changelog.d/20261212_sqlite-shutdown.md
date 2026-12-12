<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Service worker shutdown
-->

# Fixed (2026-12-12 — service restart)

- The recovery and notification workers close their SQLite connections on shutdown. After the last server stops, restarting in the same process uses the newly configured database directory.
