<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Closed-loop calibration
-->

# Fixed (2026-12-13 — Closed-loop calibration)

- The v2 closed loop preserves the current session on invalid starts. Send
  0.1–100 Hz and amplitude and aggressiveness in 0.1–1. Tuning rejects NaN.
- Empty and metadata-only packets no longer advance calibration. Start and
  ingest reject unknown keys and coerced types with HTTP 422. Send JSON
  numbers, use nonnegative readings except for temperature, and keep
  coherence and quality in [0, 1].
