<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Alembic schema drift alignment and CI gate
-->

# Fixed (2026-12-14 — Alembic schema parity alignment and CI gate)

- Added reversible head migration `f9a0b1c2d3e4` creating `notification_preferences` and `notification_rules`, adding the seven extended `notifications` columns, backfilling and enforcing `nullable=False` on legacy server-defaulted columns across `generic_store`, `notification_escalation_policies`, and `questionnaire_responses`, and aligned ORM index declarations in `commerce.py` and `personalisation.py` so `alembic check` passes cleanly.
- Added `tools/check_alembic_drift.py` and wired it into `tools/preflight.py` and `.github/workflows/ci-static-analysis.yml` (plus live PostgreSQL verification in `tests/integration/test_postgres_parity.py`) so unmigrated ORM schema drift fails locally and in CI.
