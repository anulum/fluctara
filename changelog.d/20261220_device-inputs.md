<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Device connection input checks
-->

# Fixed (2026-12-20 — Device command validation)

- Malformed WebSocket commands now return an error without dropping an active device stream. REST and WebSocket connections reject quoted or numeric qualification flags and require positive finite numbers for synthetic signal rates.
