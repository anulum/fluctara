<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Account stores close their worker connections
-->

# Fixed (2026-12-14 — account stores close their worker connections)

- The refresh-token, MFA, e-mail verification and passkey stores and the
  login and MFA attempt guards close a worker thread's SQLite connection when
  that thread exits, as the user store does.
- `LoginGuard`, `MFAAttemptGuard` and `AuthAuditStore` gain `close()`, and
  `reset_user_store()` closes them with the other account stores.
