<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — In-memory research collaboration
-->

# Changed (2026-12-19 — separate collaboration stores)

- Each `ResearchCollabSuite` now keeps agreements, access requests, comments, dataset versions and sites
  in separate stores that write to one activity feed. Existing imports from
  `fluctara.researchcollab.suite` and the public method signatures are unchanged.
