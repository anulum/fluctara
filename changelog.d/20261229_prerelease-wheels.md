<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Weekly dependency check for a Python prerelease
-->

# Changed (2026-12-29 — weekly dependency check for a Python prerelease)

- When a dependency has no wheel yet for the Python prerelease, the weekly
  dependency check ends with a warning that says "Not tested" and names the
  project. Every other failure still turns the run red.
