<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Device disconnection
-->

# Fixed (2026-12-27 — Device disconnection)

- Release live sensor projections, EEG windows and EVS scoring when the
  last contributing device disconnects or its account withdraws consent.
  This includes recording presets and frames from local bridges.
- Keep a shared stream active for its remaining sources. A refused frame
  cannot keep the stream alive. Changing coordinators retires the previous
  coordinator's projections.
