<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — One invalid sensor channel
-->

# Changed (2027-01-01 — One invalid sensor channel)

- A sensor channel marked as invalid switches off only itself when the closed
  loop does not read it. Until now one such channel held the whole frame, and a
  lasting fault stopped the loop. The loop still stops for a channel that it
  reads, for a fault of the whole frame and when no valid channel is left.
