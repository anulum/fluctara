<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — An experience import from a changed account is refused cleanly
-->

# Fixed (2026-12-18 — an experience import from a changed account is refused cleanly)

- `POST /api/v1/studio/experience-bundles/import` now applies its expected-account check (`X-Fluctara-Account-ID`) after the whole upload has been read. It used to refuse first and close the connection with upload bytes still unsent. A proxy writing those bytes then reported a connection reset, and the app showed its generic failure instead of "The project, reference or retry identity changed". The answer is still 409 with the same detail.
- Because the check now waits for the whole upload, a request from a changed
  account that has another fault gets that fault's answer first. That means 415
  for a file that is not ZIP, 413 or 422 for a declared or read length outside
  its bound, or the processing timeout. The 409 also comes after the server has
  created the signed-in owner's private working directory, if it was missing,
  and spooled the upload into private temporary custody. That custody is closed
  on the refusal, and nothing is imported or saved.
