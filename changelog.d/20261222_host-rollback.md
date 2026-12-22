<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Changelog fragment: return to the previous release
-->

# Added (2026-12-22 — Return to the previous release)

- `deploy/rollback.sh` returns the production host to the previous release. It
  saves the present databases, restores a named backup set on request, and
  requires a decision when the two releases have different migrations.
