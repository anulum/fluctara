<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Film renderers close the encoder's pipes
-->

# Fixed (2026-12-14 — film renderers close the encoder's pipes)

- The film and programme-video renderers close the encoder's pipes and wait
  for the process on every path. A refused or interrupted encode left the
  error pipe open.
