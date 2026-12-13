<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Partner webhook rosters
-->

# Fixed (2026-12-13 — Partner webhook rosters)

- Webhook lists now skip entries owned by another partner. The hub
  fetches up to 500 records per query in roster order. Edits to returned
  partner and event lists no longer change stored subscriptions.
- Partner key migration reports count only successful conversions and
  preserve a concurrent operator's replacement key.
