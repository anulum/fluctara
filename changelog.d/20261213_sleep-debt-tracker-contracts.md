<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Changelog fragment for sleep debt tracker contracts
-->

# Fixed (2026-12-13 — Sleep debt tracker arithmetic and bounds)

- Fix double-subtraction in `SleepDebtTracker.log_sleep` so oversleep nights recover `0.7` times the surplus above `target_hours` down to a `0.0` floor rather than subtracting `1.7` times the surplus.
- Reject booleans, non-numeric values, non-finite floats, and out-of-range `target_hours` (`(0, 24]`), `decay_rate` (`[0, 1]`), and `hours` (`[0, 24]`) in `SleepDebtTracker` with `ValueError`, and type `recommended_session_adjustment()` via `SessionAdjustment`.
