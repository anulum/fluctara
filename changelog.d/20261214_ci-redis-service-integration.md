<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Live Redis service container job in integration CI
-->

# Added (2026-12-14 — Live Redis service container job in integration CI)

- Added a pinned `redis:7.4-alpine` service container job (`redis`) to `.github/workflows/ci-integration-runtime.yml`, registered it in `tools/ci_workflow_policy.json` and `tools/ci_command_parity.json`, and added `tests/integration/test_redis_service_parity.py` to exercise shared counters, webhook replay storage, safety flight-bundle storage and cross-worker WebSocket pub/sub against live Redis without skip markers.
