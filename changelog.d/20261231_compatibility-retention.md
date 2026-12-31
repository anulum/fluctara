<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Compatibility records in server memory
-->

# Changed (2026-12-31 — compatibility records in server memory)

- The compatibility APIs now limit how many items one account can keep
  in a server process. Most histories keep the last 16 items per kind
  and release the oldest item and its dependent data first. A variable
  record over 64 KiB returns HTTP 422 without replacing earlier data.
  The API reference lists each route's limits and which totals survive.
