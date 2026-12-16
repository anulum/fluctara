<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Runtime image raises shadow-utils
-->

# Security (2026-12-16 — runtime image shadow-utils)

- The runtime image installs Debian's fixed shadow-utils packages, `login.defs`
  and `passwd` 1:4.17.5-0+deb13u1, for CVE-2026-150246; the base image still
  carried 1:4.17.4-2.
