<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Double-blind active versus sham personal studies
-->

# Added (2026-12-16 — double-blind active versus sham personal studies)

- Personal studies can be created with `masking` `double_blind_active_sham`
  and an audio preset (`carrier_hz` 100-1000 Hz and `beat_hz` 1-30 Hz in 0.5 Hz
  steps, `session_minutes` 5-60) instead of two programmes. Arm A plays the
  binaural beat, arm B a matched sham without a beat; both are 20 s seamless
  loops at -16 LUFS within 0.05 LU and at most -1 dBTP true peak.
- The allocation is drawn with the system's cryptographic random generator,
  stored sealed, and committed to in the protocol, whose intervention periods
  read `concealed`. Snapshots, analyses and exports reveal it with its nonce
  once the study is completed or stopped; until then the analysis has no
  analysable period.
- New routes issue today's opaque playback ticket, return the period's sound
  without naming its arm, and confirm the playback, which the period's
  observation now needs. A database migration adds the sealed allocation and
  playback columns.
