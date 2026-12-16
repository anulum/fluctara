<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Personal study health records under the biometric choice
-->

# Changed (2026-12-16 — personal study health records under the biometric choice)

- Personal self-tracking studies keep observations, deviations and the text of
  adverse events and stops only while `PUR-BIOMETRIC` allows collection.
  Without it, recording an observation, a deviation or an adverse event below
  the stop threshold answers `403` `privacy_choice_required`.
- A manual stop, or an adverse event at or above the stop threshold, always
  stops the study. Without the choice only a fixed sentence is kept; an adverse
  event becomes a service-recorded safety stop with no description and no
  severity.
- Without the choice, study lists, snapshots, analyses and exports leave the
  observations, deviations and reported text out.
- Withdrawing or refusing `PUR-BIOMETRIC` deletes these health records and
  reduces stops to their fixed sentences; protocol, schedule, status and safety
  vetoes stay, so a study can continue after a new grant.
