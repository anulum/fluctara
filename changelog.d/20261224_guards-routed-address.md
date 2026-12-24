<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Guards read the routed address
-->

# Security (2026-12-24 — guards read the address that the router matches)

- The checks for sign-in, request rate, quota, upload size and purchase pages
  now read the same address as the router. They used a form of it from which
  tabs and line breaks had been removed. No protected route was open.
