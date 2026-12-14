<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Changelog fragment for knowledge-base search contracts
-->

# Fixed (2026-12-13 — Knowledge-base search contracts)

- Protect lazy initialisation of the offline knowledge-base store in `/api/v1/knowledge` with a module lock while preserving deferred engine loading at startup.
- Enforce strict request validation across `GET /api/v1/knowledge/search`, `POST /api/v1/knowledge/search`, and `GET /api/v1/knowledge/{entry_id}`: forbid unknown JSON body keys, enforce strict string types and length bounds, and reject blank categories, blank entry identifiers, and ASCII control characters with `422`.
