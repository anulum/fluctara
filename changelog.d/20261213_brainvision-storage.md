<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — BrainVision recording integrity
-->

# Fixed (2026-12-13 — BrainVision recording integrity)

- BrainVision rejects samples that would overflow or round to zero and
  checks marker timing before replacing recording files. The writer
  packs one frame at a time and the reader decodes blocks of frames.
