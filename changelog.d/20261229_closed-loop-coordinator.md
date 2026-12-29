<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Closed-loop observations
-->

# Fixed (2026-12-29 — Closed-loop observations)

- Keep EEG channel profiles, the stream membership log and admission
  decisions intact when Python callers edit returned data. Asking for
  zero or fewer admission receipts now returns an empty list.
- Exercise scoring, rule selection, sensor admission and EEG pooling
  with the production signal processors. Check strap recovery and
  disconnection with both the native and Python projectors.
