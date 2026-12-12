<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Mood journal and questionnaire choices
-->

# Fixed (2026-12-12 — mood journal and questionnaire choices)

- Recording or reading mood and questionnaire results requires biometric consent in both therapy APIs. Without it, the profile and tracker omit diary entries.
- Declining or withdrawing removes those reports while keeping session history and preferences. Crisis resources and the questionnaire catalogue remain available.
- PostgreSQL now confirms a first insert from the returned row, preventing duplicate first entries in journals and assessment histories.
- Therapy session audit events fit PostgreSQL while retaining the full unique part of the session identifier.
