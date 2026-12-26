<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Device listener ownership
-->

# Fixed (2026-12-26 — Device listener ownership)

- Route device samples to WebSocket queues for the owning account.
  Activity on another account can no longer evict a pending sample.
  The socket still checks ownership before sending each sample.
