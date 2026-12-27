<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — EEG dataset validation
-->

# Fixed (2026-12-27 — EEG dataset validation)

- Report unreadable EEG telemetry during the BIDS privacy scan and keep
  checking the other files. An incomplete scan blocks publication.
- Check Parquet columns in batches so the scan can find participant
  identifiers containing non-ASCII text, quotes and backslashes without
  converting the entire dataset to a second copy in JSON.
