<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Dockerfile lint coverage
-->

# Changed (2026-12-19 — lint every tracked Dockerfile)

- CI and local preflight run Hadolint 2.16.1 on all tracked Dockerfiles, including the development container.
  Run `bash tools/lint_dockerfiles.sh` to reproduce the check locally.
