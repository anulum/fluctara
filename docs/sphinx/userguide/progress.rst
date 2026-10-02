SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Account-owned progress overview

Your progress
=============

Open Progress from the Practice navigation or Discover after signing in. The page is available in English and Slovak. It reads your existing account; it does not create a second profile or store personal copies in the browser.

Understanding the sections
--------------------------

Server-timed rewards show your level, XP, coins and UTC streaks. The server's session receipts determine these counters. Reported sessions show the most recent 100 saved analytics records, their total reported minutes, average minutes and reported completed count. Total saved records also shows how many records exist outside that window. No calendar-month filter is applied; an older reported session can appear when it was saved recently. Reported analytics and goals do not award rewards.

Reported goals show up to 100 newest saved goals, their values and supplied units. The displayed target state is caller-reported and is not automatically measured from listening. Achievements distinguish earned entries, server-supported criteria and criteria not yet implemented. Catalogue names/descriptions retain the server's source language. Hidden catalogue entries appear only after earning. A record of activity does not establish a health benefit.

Refreshing and account changes
------------------------------

Refresh progress clears the previous result while all three current reads load. A failed or unsupported response displays an error and lets you refresh again; there is no automatic retry or fabricated fallback. Requests are bounded to 15 seconds. Leaving the page or changing accounts cancels the previous request and clears its personal data. If the session is anonymous, sign in to open the overview. Empty accounts see explicit empty states and zero counts.

Use Open Rewards for the existing leaderboard and reward controls, and Open Analytics for the existing analytics workspace. Progress itself only reads the account's retained records. It neither awards XP nor edits goals, recommendations, clinical measurements or membership rights. These three API reads can observe different instants if another session completes while they run.

Operator notes
--------------

The page uses the normal static-export application and existing backend routes. No environment key, provider activation, hardware, schema migration or new paid tier is required. The copied API-consumption snapshot must match the application source commit. A rollback reverts the paired source changes without deleting reward balances, reports or goals. Production publication and deployment are separate operator steps.
