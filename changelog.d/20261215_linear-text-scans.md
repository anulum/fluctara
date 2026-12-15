<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Linear-time scans of card text and LSL headers
-->

# Fixed (2026-12-15 — linear-time scans of card text and LSL headers)

- The resonance-card privacy scan matches e-mail addresses with bounded
  repetitions, and the LSL header reader strips comments and splits tags in one
  pass. Crafted input could make both take quadratic time.
- An LSL header with a `<` that is never closed is refused as malformed; it was
  skipped.
