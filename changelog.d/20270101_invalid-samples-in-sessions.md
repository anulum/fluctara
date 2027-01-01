<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Invalid samples in sessions
-->

# Fixed (2027-01-01 — Invalid samples in sessions)

- A listening session no longer scores EEG samples or beat intervals that the
  sensor marks as invalid, such as those of an optical sensor without skin
  contact. The values as sent stay in the `frame` of the reading.
- Samples marked as invalid no longer move the phase filters of their channel,
  so they cannot colour the readings of the valid samples after them.
- The combined EEG estimate names the right channels when a device sends other
  signals before its EEG.
- A channel that is released from the oscillator model stops driving it at once.
  Its last observation stayed active until the next session.
