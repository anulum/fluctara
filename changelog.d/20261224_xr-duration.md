<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — XR fixation durations
-->

# Fixed (2026-12-24 — XR fixation durations)

- Invalid gaze durations or a session total that would overflow now return
  HTTP 400 before any fixation in the batch is saved. Earlier measurements
  remain readable.
