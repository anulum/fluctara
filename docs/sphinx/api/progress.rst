SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Account-owned progress overview

Progress overview
=================

The authenticated progress API composes existing Rewards and Analytics persistence. All three operations take the account from its signed-in session. A user_id query never selects another account. Anonymous requests return 401; reads make no reward, session or goal writes.

GET /api/v1/progress/summary
----------------------------

The additive wire version is progress-overview.v1. Existing user_id, progress, metrics, goals and achievements_count keys remain. The achievements_count is the number of retained earned identifiers; unknown historical identifiers need not exist in the current catalogue. The application renders known earned entries from /achievements.

recorded_session_limit=100 and goal_limit=100 are explicit read bounds. recorded_session_count counts all analytics records belonging to the caller. metrics cover only the newest 100 records ordered by database creation time, including reports whose supplied session date is old. time_range is recent_records, replacing the incorrect month label: there is no calendar filter. total_duration_min and avg_duration_min are minutes; completion_rate is the recorded completed fraction from 0 to 1. Empty counts, durations and fraction are zero. The session_source is reported_analytics_records. These caller-reported records differ from server-timed listening receipts and do not award XP.

goals contain at most 100 newest saved goal records. The goal_source is reported_goal_progress; current_value, target_value, unit and achieved retain the caller's stored reports. A goal read does not automatically derive progress from listening or certify attainment.

progress retains server-recorded reward counters: XP, coins, completed-session counts, whole listening minutes and current/best UTC streaks. XP and streaks are not clinical measurements. Rewards and report totals can differ because their sources differ. This additive summary metadata requires no data migration.

GET /api/v1/progress/achievements
---------------------------------

earned contains known earned catalogue entries, including a hidden entry only once earned. available contains the visible catalogue. Names/descriptions retain their source language and are displayed as text. evaluated=false means the server does not keep the criterion and cannot award that entry. Existing earned provenance is preserved; this endpoint does not check client statistics or issue rewards.

GET /api/v1/progress/level
--------------------------

Returns user_id, level from 1 to 20, cumulative xp, xp_to_next_level and current/best UTC streak days. At a level boundary the next full span remains; xp_to_next_level=0 only at maximum level. This is an independent current read and need not share a SQL snapshot with a concurrent summary request.

Example and compatibility
-------------------------

Use GET /api/v1/progress/summary with the existing authenticated cookie session, then read /achievements and /level. A newly signed-in account has zero counters, empty goals/earned entries and the source-defined available catalogue. The app /progress uses all three reads, admits the exact overview version and owner fields, and rejects unsupported/malformed responses instead of claiming a successful overview.

Client reads have a 15-second deadline with no automatic retry. Cancellation, changed session generation, authentication or HTTP/network errors clear rendered personal results and offer an explicit translated refresh. Account switches destroy the previous account's workspace. Existing Rewards and Analytics surfaces remain linked. The descriptive capability insight.progress.overview requires authentication and recorded-progress provenance; it establishes no new membership tier.

Persistence and rollback
------------------------

No tables or stored rows change. The corrected time_range label may affect a client that incorrectly depended on month; consumers must use recent_records and the explicit limits/counts. Local source rollback reverts the UI and additive projection metadata while preserving every existing reward/session/goal row. A deployment remains an operator action. The old API shape and legacy interfaces stay available until their independent replacement/retirement gates are met.
