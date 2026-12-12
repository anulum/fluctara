<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Closed-loop mirror recovery
-->

# Fixed (2026-12-12 — Closed-loop recovery)

- A late stop no longer recreates an account’s loop after a database restore
  removes its session. Restarting on the same coordinator rejects replies
  from the lost session.
