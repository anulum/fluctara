<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Approved removals of public Python names
-->

# Changed (2026-12-22 — Approved removals of public Python names)

- The interface check accepts a removed public Python name only when
  `tools/python_api_removals.toml` lists it with a reason. Every other removal
  or change still fails, and so does a comparison that did not finish.
