<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Each processing purpose has its own notice version
-->

# Changed (2026-12-15 — each processing purpose has its own notice version)

- Every purpose in the privacy registry carries a `notice_version`, published
  in `GET /api/v1/privacy/registry`. A consent decision is current only under
  the version of its purpose, so revising one notice leaves the decisions for
  the other purposes in force.
- `POST /api/v1/privacy/consent` and `/processing/check` accept a request
  without `notice_version` and use the purpose's current one; a request naming
  an earlier version is refused as before.
- `GET /api/v1/privacy/consent` adds `current_notice_version` and reports a
  decision taken under an earlier notice as `missing`. It reported such a
  decision as `granted`.
- A `privacy_choice_required` refusal names the purpose's `notice_version`.
- A body-profile revision is checked against the notice version of its own
  purpose.
