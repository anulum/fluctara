<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — LSL source discovery
-->

# Fixed (2026-12-27 — LSL source discovery)

- Open an LSL signal or marker stream as soon as its type and optional
  name match. Previously the search always took the full timeout.
- Reject a non-positive or non-finite timeout before starting a search.
- Keep synthetic LSL recordings on their own outlet. Check the target
  and runtime before advertising it and stop publishing when recording ends.
