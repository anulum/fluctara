<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — EEG recording validation
-->

# Fixed (2026-12-27 — EEG recording validation)

- Reject non-finite event times, missing trial types and invalid EEG
  sampling frequencies during BIDS validation. Simultaneous events and
  zero durations remain valid.
- Return validation errors for malformed EEG sidecars and unreadable
  participant, channel and event tables. Continue inspecting other files.
