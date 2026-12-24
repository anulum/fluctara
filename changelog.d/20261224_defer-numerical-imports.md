<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Service startup
-->

# Changed (2026-12-24 — numerical imports at service startup)

- The service can answer its health check before loading SciPy. The first
  request that uses a signal filter, a statistical test or a Bessel function
  now pays the cost of loading that part of SciPy.
