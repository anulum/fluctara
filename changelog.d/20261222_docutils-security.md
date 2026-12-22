<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Docutils security update
-->

# Security (2026-12-22 — Docutils security update)

- The documentation and release tools use docutils 0.23.1, which fixes script
  injection through image text (GHSA-v94f-35v7-v735) and TeX injection through
  image addresses (GHSA-c3cf-rq9c-2hg9). Sphinx 9.2.0 and its theme 3.1.1 accept
  the new version.
