<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — SCIP synchrony and stateless statistics under the biometric choice
-->

# Changed (2026-12-16 — SCIP synchrony and stateless statistics under the biometric choice)

- The stateless statistics that take numbers which may be body readings now
  require the caller's `PUR-BIOMETRIC` choice before they compute and answer 403
  `privacy_choice_required` without it (owner decision 2026-12-16):
  `/api/v3/research-core/analysis/ttest` and `/analysis/anova`,
  `/api/v1/clinicalvalidation/statistics/effect-size`, `/t-test` and
  `/responder-rate`, and `/api/v1/federated/stats/private`. Nothing they receive
  is stored.
- A SCIP session record (`POST /api/v3/scip/sessions/{session_id}/record`) that
  carries measured synchrony (`pre_session_r_global`, `post_session_r_global`,
  `peak_r_global`) needs the `PUR-BIOMETRIC` choice; a record of settings alone
  does not. The SCIP reads (timeline, history, recommendations, predictions,
  optimisation and protocol analytics) show the synchrony only while the choice
  allows collection; the right-of-access export still returns what is held.
- Withdrawing `PUR-BIOMETRIC` clears the synchrony of the account's SCIP session
  records and keeps the sessions and their settings.
