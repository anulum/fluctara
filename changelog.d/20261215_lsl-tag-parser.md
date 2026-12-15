<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — LSL header tags are parsed in one pass
-->

# Fixed (2026-12-15 — LSL header tags are parsed in one pass)

- The LSL header reader splits each tag into its parts with one forward scan.
  A tag with a long run of spaces could make the former pattern take
  quadratic time. Accepted and refused tags are unchanged.
