<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Newest releases of the dependencies
-->

# Changed (2026-12-29 — newest releases of the dependencies)

- Move httpx2 and httpcore2 to 2.18.4 (test client and optional SCPN comparison).
- Move boto3 and botocore to 1.45.10.
- Move anyio to 4.17.0. A program that is started from a single path no longer
  goes through the shell; Fluctara starts none that way.
- Move FastAPI to 0.170.4. Its automatic answer to HEAD stays off for routes that do not declare it.
- Move maturin to 1.17.3 in the project, the deployment script and every lock.
- Move coverage to 7.18.1 and typeguard to 4.8.0 (tests only), python-debian
  to 1.2.0 (licence check only) and hadolint to 2.19.0 (Dockerfile check only).
