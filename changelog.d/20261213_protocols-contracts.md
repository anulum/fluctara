<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Clinical Protocol Route Contracts
-->

# Fixed (2026-12-13 — Clinical protocol route contracts)

- Hardened `/api/v1/protocols` request and query contracts: `POST /breath/start` now validates cited breathing patterns with HTTP 422 instead of raising HTTP 500 on unknown patterns; `POST /sessions/start` validates built-in `protocol_type` values and finite JSON `config`; `POST /ans/select` enforces non-negative strict numeric HRV inputs; `POST /iaf/estimate`, `POST /iaf/from-eeg`, `POST /theta-gamma/pac`, `/…/generate`, `/templates/{protocol_id}/audio`, and `BreathHRVRequest` reject extra fields and coerced types with HTTP 422; `GET /templates/popular` validates `limit` in 1–50; and `GET /templates/search` refuses blank queries with HTTP 422.
- Served reference metadata cards for all eight built-in protocol types on `GET /api/v1/protocols/info/{protocol_type}` while returning HTTP 404 for unknown types, replaced the `TYPE_CHECKING` import guard with structural `Protocol` interfaces preserving lazy startup imports, replaced the consent override in `test_protocols_routes.py` with isolated rights-store grants, and updated the manual and Sphinx protocol guides in parity.
