<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Official BIDS validator reports
-->

# Fixed (2026-12-28 — Official BIDS validator reports)

- Reject an official BIDS validation run with an unreadable issue list or a failed command that reports no errors. Keep the reported errors when the validator explains the failure. Invalid command arguments now appear in the validation report.
- Review saved validator output with its exit status and set separate waiting limits for the version query and dataset check. The defaults remain 15 and 60 seconds.
