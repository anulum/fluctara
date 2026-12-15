<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — GENUS cognitive results kept only under PUR-COGNITIVE
-->

# Changed (2026-12-15 — GENUS cognitive results kept only under their own choice)

- A new optional purpose, `PUR-COGNITIVE` (explicit grant, notice version
  `2026-12-15.1`), governs the GENUS cognitive battery's results, as the owner
  decided for health data under GDPR Article 9. Every `/api/v1/genus/assess/*`
  and `/api/v1/genus/score/*` route answers 403 `privacy_choice_required`
  without it and keeps nothing.
- Kept results are stored, sealed at rest, survive a restart and remain the
  baseline of later results of the same test. They were held in process memory
  before and lost on every restart.
- Withdrawing or refusing `PUR-COGNITIVE` deletes the stored results
  (`RET-COGNITIVE`, retention registry `2026-12-15.1`); account erasure deletes
  them too. Each kept and erased result appears in `GET /api/v1/privacy/audit`
  without any score.
- `GET /api/v1/genus/results` now also names each result's `phase`.
- The purpose registry version is `2026-12-15.1`; clients sending context events
  read it from the context schema as before. Decisions for the other purposes
  keep their notice versions and stay valid.
- The group research export tool asks the processing gate with each purpose's
  own notice version instead of the registry version, so a current grant still
  counts after the registry version moved.
- `fluctara.api.v1.genus.erase_user_data` is removed: GENUS keeps no process
  memory, and account erasure deletes the stored results with the generic store.
