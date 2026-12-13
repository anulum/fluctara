<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — SDK Admin licensing
-->

# Fixed (2026-12-13 — SDK Admin licensing)

- SDK Admin saves the selected tier and contact email. Organization cards
  display names as text and require confirmation before replacing a license.
- The V1 SDK rejects unknown registration fields and tiers, incomplete
  contacts, blank required values and non-finite settings with HTTP 422.
  A rejected tier change preserves the current license and key.
