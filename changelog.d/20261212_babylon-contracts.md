<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Cosmic observations
-->

# Changed (2026-12-12 — Cosmic observations)

- Ignore invalid seismic magnitudes and oversized numeric inputs. A feed
  without usable magnitudes now leaves the seismic index unavailable.
- The combined context now reports the sky snapshot time, including on
  cache hits. Python callers can reuse one context for multiple settings
  without fetching the feeds again.
