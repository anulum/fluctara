<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Rights of a tenant's owner
-->

# Fixed (2026-12-31 — Rights of a tenant's owner)

- Only an owner of a tenant deletes it and gives, changes or removes the role
  `owner`. An admin could do all of it. The roles are `owner`, `admin` and
  `member`; another word is refused.
- `PATCH /api/v1/tenants/{tenant_id}` refuses a `plan`. No paid function reads
  the plan of a tenant.
