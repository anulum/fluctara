<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — SCPN knowledge store
-->

# Fixed (2026-12-13 — SCPN knowledge store)

- `KnowledgeStore.retrieve` now matches mixed-case fact keys case-insensitively
  while preserving display casing, folds blank queries to `None`, and rejects
  non-string, blank, or control-character fact keys and values.
- `KnowledgeStore.load_from_catalogue` now reads UTF-8 JSON explicitly, accepts
  an optional `catalogue_path`, validates catalogue structures, falls back to
  parameter IDs on blank names, omits empty parentheses for value-only entries,
  and is documented across both SCPN API guides.
