<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — GENUS Cognitive Assessment and Scoring Contracts
-->

# Fixed (2026-12-13 — GENUS cognitive assessment and scoring contracts)

- Hardened `/api/v1/genus` request and scoring contracts: `CognitiveScoreRequest`, `CognitiveAssessmentRequest`, and `GenusSessionRequest` now enforce `extra="forbid"`, strict integer/number/boolean validation (refusing coerced booleans and non-boolean Shulman flags), non-negative counts and timings, positive `total` and `duration_s`, trail version `A`/`B`, and `n_level` in `1–9`; `POST /api/v1/genus/score/face-name` enforces `correct <= total`, `POST /api/v1/genus/score/n-back` enforces `total > hits + misses`, and `POST /api/v1/genus/score/verbal-fluency` honours explicit `duration_s`.
- Returned detached deep copies from `GET /api/v1/genus/protocol`, replaced truthiness fallbacks with explicit `None` checks across GENUS scorers, completed docstrings and 100% dual-environment statement/branch coverage across `fluctara.api.v1.genus` and `test_genus_routes.py`, and restored manual/Sphinx parity in `docs/manual/api/clinical.md` and `docs/sphinx/api/clinical.rst` with `.. automodule:: fluctara.api.v1.genus`.
