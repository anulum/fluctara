<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — biometric consent for voice twins
-->

# Fixed (2026-12-12 — digital twin privacy)

- The voice panel checks permission before sending personal levels. Both v1 voice twin paths and v3 digital twin creation and recommendations require an active `PUR-BIOMETRIC` grant. A missing or withdrawn choice returns HTTP 403 with `privacy_choice_required`.
- Withdrawing consent removes the account's stored levels, compatibility profiles and learned recommendations. Granting consent again starts with an empty twin.
