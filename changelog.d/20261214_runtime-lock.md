<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Runtime lock follows the refresh
-->

# Changed (2026-12-14 — runtime lock follows the refresh)

- The runtime requirement lock that the container and the deployment scripts
  install, and its SBOM, are regenerated at the refreshed versions. The
  generators move to uv 0.13.15 and cyclonedx-bom 9.0.2.
