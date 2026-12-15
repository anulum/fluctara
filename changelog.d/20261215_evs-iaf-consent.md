<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — consent for EVS and individual alpha frequency
-->

# Changed (2026-12-15 — consent for EVS and individual alpha frequency)

- EVS and IAF inputs require biometric consent, including one-time calculations. Withdrawal removes scores and derived state while preserving separate session fields and safety flags.
- Clients must now post a JSON body containing `peak_evs` to both washout peak routes. A query value alone returns 422.
