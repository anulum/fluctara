# Fluctara HRV Extras Parity Batch

Date: 2026-04-21T06:21

## Scope
- Added a new `hrvextras` API router under `src/fluctara/api/v1/`.
- Wired the router into the lazy registry.
- Added integration coverage for `/api/v1/hrv/scan` and `/api/v1/hrv/adjust`.
- Updated router-count assertions in startup and E2E coverage.

## Validation
- `ruff check src/fluctara/api/v1/hrvextras.py tests/integration/test_hrvextras_module.py tests/integration/test_final_routes.py tests/unit/test_startup.py tests/e2e/test_complete_e2e.py`
- `ruff format --check src/fluctara/api/v1/hrvextras.py tests/integration/test_hrvextras_module.py tests/integration/test_final_routes.py tests/unit/test_startup.py tests/e2e/test_complete_e2e.py`
- `mypy src/fluctara/api/v1/hrvextras.py tests/integration/test_hrvextras_module.py`
- `pytest tests/integration/test_hrvextras_module.py tests/integration/test_final_routes.py tests/unit/test_startup.py tests/e2e/test_complete_e2e.py -q -k 'hrv or test_registry_load_produces_all_routers or test_rest_router_count or test_hrv_scan_route_exists or test_hrv_adjust_route_exists'`

## Notes
- The new integration tests use an authenticated client fixture with a locally generated token.
- No push was performed.
