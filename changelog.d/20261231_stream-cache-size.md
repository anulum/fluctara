<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Size of the stream cache
-->

# Fixed (2026-12-31 — Size of the stream cache)

- The rendered files of `GET /api/v1/stream/audio` stay within 8 GiB together, or
  within `FLUCTARA_STREAM_CACHE_MAX_BYTES`. The files that nobody asked for
  longest make room. Before, only files older than an hour were deleted.
