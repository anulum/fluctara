<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Expansion inputs
-->

# Fixed (2026-12-13 — Expansion inputs)

- Expansion session starts now require a catalogue protocol and finite
  numbers in settings. Score updates require JSON numbers from 0 to 10.
  Send `{"score":4.5}` instead of `{"score":"4.5"}`.
- Parameter previews reject intensities outside the 0 to 1 interval.
  Invalid inputs return HTTP 422 before changing session records.
