<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Repaired package for building the manual
-->

# Security (2026-12-28 — denial of service in a package that builds the manual)

- The manual is built with pymdown-extensions 14.1. It repairs three published
  flaws that let crafted Markdown stop the build. The server and the published
  pages do not contain the package.
