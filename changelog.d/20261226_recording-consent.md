<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Consent for catalogue recording playback
-->

# Fixed (2026-12-26 — BrainFlow recording consent)

- Catalogue playback now requires an owner and a biometric consent checker.
  Both recording entry points check the grant before opening files and again
  before streaming. Missing consent raises `BiometricChoiceRequiredError`.
