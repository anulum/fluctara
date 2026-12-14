<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Integration hub contracts
-->

# Fixed (2026-12-13 — Integration hub contracts)

- Integration hub partner and webhook registration payloads now enforce strict
  JSON string types, reject unknown fields, validate optional `local@domain`
  contact addresses, and require `http` or `https` callback URLs with
  explicit hostnames before mutating stored records.
- Integration hub path identifiers, tier query parameters, webhook event lists,
  and explicit template category filters now reject blank, whitespace, and
  control-character values with HTTP 422, with matching constraints published
  in OpenAPI and both operator guides.
