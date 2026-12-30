<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Measure qualification evidence deadlines
-->

# Fixed (2026-12-30 — measure qualification evidence)

- Measure qualification now checks whether the cited evidence and corrections
  still support the decision. When support lapses, the next read or write
  records the suspension of the affected stage and its active dependants.
  A stage that reaches its own deadline still expires.
- Python callers can still use `unresolved_measure_adverse(evidence, stage)`.
  It checks corrections at the current UTC time. Pass `now` by keyword to
  check a past decision. A correction without a deadline does not expire.
