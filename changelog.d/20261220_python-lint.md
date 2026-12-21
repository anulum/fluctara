<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Python module commands
-->

# Changed (2026-12-20 — Python module commands)

- Run the offer builders, catalogue exports, figure sweep and public site
  generators from the repository root as modules, for example
  `python -m tools.build_offer_videos --help`. The tools no longer modify
  the Python import path.
- Statistics load the SciPy implementation on demand when the compiled
  engine is unavailable.
