<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — API error responses
-->

# Fixed (2026-12-20 — HTTP error details)

- API requests that fail inside a library now receive an operation-specific
  message; explicit validation rules still explain which input to change.
  For example, malformed soundscape receipts no longer expose native decoder
  diagnostics.
- HTTP status codes are unchanged.
