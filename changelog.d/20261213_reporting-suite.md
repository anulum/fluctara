<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Reporting Suite Custody and Lifecycle Contracts
-->

# Fixed (2026-12-13 — Reporting suite custody and lifecycle contracts)

- Hardened `ReportingSuite` in `src/fluctara/reporting/suite.py`: deep-copied nested report metadata and returned detached snapshots from `generate_report()`, `create_schedule()`, and `create_submission()` so caller mutations cannot corrupt internal state; rejected boolean `limit` values in `list_reports()`; enforced non-blank `tenant_id` on schedules and non-blank `authority` on regulatory submissions; refused resubmission of decided (`approved`/`rejected`) submissions; and kept `submitted_at` and `response_at` timestamps consistent across status transitions.
- Completed docstrings across `fluctara.reporting.suite` and `tests/unit/test_reporting.py` with 100% dual-environment statement/branch coverage, corrected stale `/api/v1/reporting` type/dashboard descriptions in `docs/manual/api/analytics.md` and `docs/sphinx/api/analytics.rst` in parity, and added `.. automodule:: fluctara.reporting.suite`.
