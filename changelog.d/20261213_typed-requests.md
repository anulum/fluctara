<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Typed request interpretation
-->

# Fixed (2026-12-13 — Typed request interpretation)

- The V2 text interpreter recognises whole words and phrases in English,
  Slovak, German, French and Spanish. Asking for a recommendation no longer
  matches the stop keyword inside the word “recommend”.
- Each account keeps up to 50 conversations with 100 complete turns each.
  Concurrent requests preserve prompt and reply pairs.
- Unsupported languages, blank prompts, invalid conversation identifiers
  and incorrectly typed duration or intensity values now return HTTP 422.
