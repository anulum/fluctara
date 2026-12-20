<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Biometric processing across workers
-->

# Fixed (2026-12-20 — Biometric processing across workers)

- After a change of biometric consent on another worker, the next request
  discards the previous heart-rate variability buffer and closed-loop
  controller. A change during signal processing prevents the old result from
  being returned. Synthetic demonstrations keep their separate buffer.
