<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Resetting the account stores closes them
-->

# Fixed (2026-12-14 — resetting the account stores closes them)

- `reset_user_store()` closes the user, refresh-token, MFA, e-mail
  verification and passkey stores it drops: the calling thread's connection,
  and the shared connection of an in-memory store.
