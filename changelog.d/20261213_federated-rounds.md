<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Federated rounds
-->

# Fixed (2026-12-13 — Federated rounds)

- Federated rounds preserve finite weighted means even when intermediate
  products overflow. Submitting a member update no longer loads every
  participant record. Membership and revocation checks remain in force.
- Send nonnegative integer sample counts and a positive participant
  minimum. Numeric strings, booleans in numeric fields, blank labels and
  mixed protocol batches return 422. Unrepresentable private releases
  return 400.
