<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Readings without a frame
-->

# Fixed (2026-12-31 — Readings without a frame)

- The `data` of a session tick and of `ingest` on `/ws/closedloop` holds at most
  256 channels of each kind, 65,536 samples of a channel, 4,096 heart intervals
  and 4,096 glucose readings. More, or a reading that is no finite number, is
  refused with the name of the field, and the socket stays open. A frame had
  such limits already.
