# Fluctara Parity Master Plan

**Status:** active tracker
**Baseline verified:** backend `main` has `172` REST routers and `15` WebSocket routers as of 2026-04-21
**Purpose:** one canonical plan for backend parity, frontend parity, cross-wiring, and later architecture cleanup

This file is the working tracker. Update it as parity lands. Keep the older audit and handover docs for history only.

## Order

1. Backend material parity
2. Frontend parity
3. Cross-wiring
4. Architecture and naming cleanup

Do not start step 4 until steps 1-3 are materially complete.

## Status Legend

- `TODO` - not started
- `IN_PROGRESS` - being worked now
- `BLOCKED` - blocked by a missing dependency, upstream gap, or unresolved design choice
- `DONE` - committed on `main` and verified

When marking `DONE`, add:
- commit hash
- verification command(s)
- session log path

## Backend Material Parity

### Done on `main`

- CGP split routers and follow-on temporal / IAF / theta-gamma / chakra / circadian / questionnaire work
- ANS
- HRV extras
- LIF
- Chakra assessment session
- Progress
- Visual
- Analytics charts
- Body atlas
- Profiles export
- SCPN frequency catalogue routes
- Legacy generation aliases
- WebSocket compatibility aliases
- `biometricloop.py` surface via `/api/v1/biometrics/loop/*`
- `stochasticbitstream.py` surface via `src/fluctara/api/v1/scpn.py` and `src/fluctara/scpn/bridge.py`

### Audit findings

- `lif.py` has been added on `main` and is now represented by `src/fluctara/api/v1/lif.py`.
- `chakraassessmentsession.py` has been added on `main` and is now represented by `src/fluctara/api/v1/chakraassessmentsession.py`.
- `phase6a.py` subrouters are now exposed through logical wrappers `eeg.py`, `gamma.py`, and `effectiveness.py`; the underlying monolith split remains pending.
- `wearablescompat.py` and `phase6a.py` already exist; the remaining work there is split / cleanup, not first-time porting.
- `/generate-*` aliases and WebSocket compatibility aliases are still pending.

### Remaining named backend gaps

| Item | Status | Notes |
|---|---|---|
| `lif.py` | DONE | commit `80f50a2`; verified with `./.venv/bin/ruff check src/fluctara/api/v1/lif.py src/fluctara/api/v1/registry.py tests/integration/test_lif_module.py tests/integration/test_final_routes.py tests/unit/test_startup.py tests/e2e/test_complete_e2e.py`, `./.venv/bin/ruff format --check src/fluctara/api/v1/lif.py src/fluctara/api/v1/registry.py tests/integration/test_lif_module.py tests/integration/test_final_routes.py tests/unit/test_startup.py tests/e2e/test_complete_e2e.py`, `./.venv/bin/mypy src/fluctara/api/v1/lif.py tests/integration/test_lif_module.py`, and `./.venv/bin/pytest tests/integration/test_lif_module.py tests/integration/test_final_routes.py tests/unit/test_startup.py tests/e2e/test_complete_e2e.py -q -k 'lif or test_rest_router_count or test_routes_registered or test_lif_routes_exist'`; session log `.coordination/sessions/CCW/codex_2026-04-21T1002_lif_parity_router.md` |
| `biometricloop.py` | DONE | represented by `src/fluctara/api/v1/biometrics.py` and `/api/v1/biometrics/loop/*`; verified with `./.venv/bin/pytest tests/integration/test_biometrics_routes.py tests/unit/test_startup.py -q`; session log `.coordination/sessions/CCW/codex_2026-04-21T1242_backend_parity_audit_closure.md` |
| `stochasticbitstream.py` | DONE | represented by `src/fluctara/api/v1/scpn.py` and `src/fluctara/scpn/bridge.py`; verified with `./.venv/bin/pytest tests/integration/test_scpn_routes.py tests/unit/test_startup.py -q`; session log `.coordination/sessions/CCW/codex_2026-04-21T1242_backend_parity_audit_closure.md` |
| `chakraassessmentsession.py` | DONE | commit `2658c10`; verified with `./.venv/bin/ruff check src/fluctara/api/v1/chakraassessmentsession.py src/fluctara/api/v1/registry.py tests/integration/test_chakraassessmentsession_module.py tests/integration/test_final_routes.py tests/unit/test_startup.py tests/e2e/test_complete_e2e.py docs/internal/PARITY_MASTER_PLAN_2026-04-21.md`, `./.venv/bin/ruff format --check src/fluctara/api/v1/chakraassessmentsession.py src/fluctara/api/v1/registry.py tests/integration/test_chakraassessmentsession_module.py tests/integration/test_final_routes.py tests/unit/test_startup.py tests/e2e/test_complete_e2e.py`, `./.venv/bin/mypy src/fluctara/api/v1/chakraassessmentsession.py tests/integration/test_chakraassessmentsession_module.py`, and `./.venv/bin/pytest tests/integration/test_chakraassessmentsession_module.py tests/integration/test_final_routes.py tests/unit/test_startup.py tests/e2e/test_complete_e2e.py -q -k 'chakraassessmentsession or test_rest_router_count or test_routes_registered or test_session_lifecycle_routes_exist'`; session log `.coordination/sessions/CCW/codex_2026-04-21T1106_chakra_assessment_session_parity.md` |
| `wearablescompat.py` split | DONE | commit `f0cea4f`; verified with `./.venv/bin/ruff check src/fluctara/api/v1/wearables.py src/fluctara/api/v1/registry.py`, `./.venv/bin/mypy src/fluctara/api/v1/wearables.py`, and `./.venv/bin/pytest tests/unit/test_startup.py tests/integration/test_wearables_compat_routes.py -q`; session log `.coordination/sessions/CCW/codex_2026-04-21T1236_wearables_logical_module_split.md` |
| `phase6a.py` split | DONE | commit `fa11cec`; verified with `./.venv/bin/ruff check src/fluctara/api/v1/phase6a.py src/fluctara/api/v1/eeg.py src/fluctara/api/v1/gamma.py src/fluctara/api/v1/effectiveness.py src/fluctara/api/v1/analyticscharts.py`, `./.venv/bin/mypy src/fluctara/api/v1/phase6a.py src/fluctara/api/v1/eeg.py src/fluctara/api/v1/gamma.py src/fluctara/api/v1/effectiveness.py src/fluctara/api/v1/analyticscharts.py`, and `./.venv/bin/pytest tests/unit/test_startup.py tests/integration/test_final_routes.py -q`; session log `.coordination/sessions/CCW/codex_2026-04-21T1232_phase6a_split_completion.md` |
| `/generate-*` aliases | DONE | commit `4b9f01b`; verified with `./.venv/bin/ruff check src/fluctara/api/v1/generationcompat.py src/fluctara/ws/compat.py src/fluctara/api/v1/registry.py tests/integration/test_generation_compat_routes.py tests/integration/test_ws_compat_routes.py tests/unit/test_startup.py tests/e2e/test_complete_e2e.py`, `./.venv/bin/ruff format src/fluctara/api/v1/generationcompat.py src/fluctara/ws/compat.py tests/integration/test_generation_compat_routes.py tests/integration/test_ws_compat_routes.py`, `./.venv/bin/mypy src/fluctara/api/v1/generationcompat.py src/fluctara/ws/compat.py tests/integration/test_generation_compat_routes.py tests/integration/test_ws_compat_routes.py`, and `./.venv/bin/pytest tests/integration/test_generation_compat_routes.py tests/integration/test_ws_compat_routes.py tests/unit/test_startup.py tests/e2e/test_complete_e2e.py -q -k 'generation_compat or ws_compat or test_registry_load_produces_all_routers or test_rest_router_count or test_ws_router_count'`; session log `.coordination/sessions/CCW/codex_2026-04-21T1204_generation_and_ws_alias_compat.md` |
| WebSocket compatibility aliases | DONE | commit `4b9f01b`; verified with `./.venv/bin/ruff check src/fluctara/api/v1/generationcompat.py src/fluctara/ws/compat.py src/fluctara/api/v1/registry.py tests/integration/test_generation_compat_routes.py tests/integration/test_ws_compat_routes.py tests/unit/test_startup.py tests/e2e/test_complete_e2e.py`, `./.venv/bin/ruff format src/fluctara/api/v1/generationcompat.py src/fluctara/ws/compat.py tests/integration/test_generation_compat_routes.py tests/integration/test_ws_compat_routes.py`, `./.venv/bin/mypy src/fluctara/api/v1/generationcompat.py src/fluctara/ws/compat.py tests/integration/test_generation_compat_routes.py tests/integration/test_ws_compat_routes.py`, and `./.venv/bin/pytest tests/integration/test_generation_compat_routes.py tests/integration/test_ws_compat_routes.py tests/unit/test_startup.py tests/e2e/test_complete_e2e.py -q -k 'generation_compat or ws_compat or test_registry_load_produces_all_routers or test_rest_router_count or test_ws_router_count'`; session log `.coordination/sessions/CCW/codex_2026-04-21T1204_generation_and_ws_alias_compat.md` |

### Backend completion rule

If a legacy module cannot import because a dependency is missing:
- still add the FLUCTARA router path
- still register it lazily in `src/fluctara/api/v1/registry.py`
- still add tests that prove the route exists or that the blocker is explicit
- still record the blocker in the session log

## Frontend Parity

### Highest-priority surface areas

| Item | Status | Notes |
|---|---|---|
| `body-atlas-3d` | TODO | `/app/atlas` depth pass |
| `ai-coach` | TODO | `/app/ai` depth pass |
| `coherence-journey` | TODO | `/app/coherence` depth pass |
| `phase51-cymatics-panel` | TODO | `/app/cymatics` depth pass |
| `heartmath-coherence-panel` | TODO | `/app/biometrics` subsurface |
| `vibrana-geometry` | TODO | `/app/vibrana` depth pass |
| `webxr-integration` | TODO | `/app/xr` depth pass |
| `multiperson-session-ui` | TODO | `/app/multiperson` depth pass |
| `gamification` | TODO | `/app/gamification` depth pass |
| `social-features` | TODO | `/app/community` depth pass |
| `rag-knowledge-browser` | DONE | frontend commit `cccc1ce`; `/app/knowledge` route backed by SCPN knowledge search/sync helpers, navigation entries, targeted Vitest coverage, `svelte-check`, navigation tests, and `npm run build` verified |
| `theta-gamma-coupling-viz` | DONE | frontend commit `1af7de8`; `/app/theta-gamma` route, API client helpers, navigation entries, targeted Vitest coverage, `svelte-check`, and `npm run build` verified |
| `arsis-controller` + `arsis-visualization` | TODO | new route surface |
| `babylon-temporal-dashboard` | TODO | `/app/cgp` tab |
| `closed-loop-visualization` | TODO | `/app/closedloop-dashboard` |

### Frontend parity rule

Build the route, state machine, and API contract first.
Only then deepen visuals and interaction details.

## Cross-Wiring

### Pending integration seams

- audio chunking and seamless generator path
- biometric live feed to player/control surfaces
- atlas / analytics / progress / personalization coordination
- WebSocket event flows
- backend alias paths to frontend route consumers
- v1 / v2 / v3 compatibility alignment

### Cross-wiring rule

Do not add a frontend surface that depends on a backend contract that is still only implied in a branch or a stale doc.
Wire against `main` only.

## Architecture and Naming Cleanup

Only after backend parity, frontend parity, and cross-wiring are all materially complete:

- normalise route names
- collapse versioned aliases where safe
- remove redundant compatibility wrappers
- standardise module naming around the actual responsibility
- keep legacy aliases until the replacement path is proven by tests

## Progress Updates

Future agents should update this file with small, explicit changes:

- change status from `TODO` to `IN_PROGRESS`, `BLOCKED`, or `DONE`
- cite the commit hash when done
- cite the exact test command used
- add the new session log path

Do not rewrite this plan wholesale unless the scope changes. Append new progress and keep the history readable.
