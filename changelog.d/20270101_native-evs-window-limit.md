<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Window limit of the native EVS scorer
-->

# Fixed (2027-01-01 — Window limit of the native EVS scorer)

- The native EVS scorer refuses a scoring window of more than 131,072 samples
  instead of reserving the memory for it. `EVSScorer` in Python has refused it
  since 0.5.3; `RustEVSScorer` now does so as well.
