<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — L16 recovery score saturates on overflow
-->

# Fixed (2026-12-13 — L16 recovery score saturates on overflow)

- A finite alignment difference whose square overflows `f64` scored a flat
  `1.0` in `compute_h_rec`, so a misalignment of `1.35e154` scored about 300
  orders of magnitude below one of `1e150`. Because the refusal engages while
  the score keeps rising, that drop cleared the refusal at the point of largest
  divergence. The overflow now saturates the score to `f64::MAX`; the bounded
  `1.0` penalty remains for non-finite entries only. Finite inputs that do not
  overflow give bit-identical results.
