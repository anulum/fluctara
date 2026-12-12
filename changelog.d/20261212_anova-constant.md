<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — One-way ANOVA
-->

# Fixed (2026-12-12 — One-way ANOVA)

- Identical constant samples now return null F and p values with
  `significant` set to false. The research API rejects nonfinite samples
  and rescales measurements before computing the F ratio.
