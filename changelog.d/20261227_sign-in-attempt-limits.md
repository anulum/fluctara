<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Limits of sign-in attempts
-->

# Security (2026-12-27 — limits of sign-in attempts)

- Guesses of a password or of a second-factor code that are sent at the same
  time share the limit of five. Until now each was compared with a count that
  did not contain the others, so that more than five could be checked.
- A failed attempt that was still under way when the account was locked no
  longer ends the lock.
