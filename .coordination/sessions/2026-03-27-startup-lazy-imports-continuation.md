# Session Log — 2026-03-27 (Startup Lazy Imports, Continuation)

## Context
Continuation of the startup optimization pass. After the first lazy-import batch, remaining hot spots were `cymatics`, `immersive`, `mobile`, `voiceai`, `advancedai`, `crossmodal`, `ws/devices`, and the multi-router `api/v1/cgp.py` import hub.

## Task 1: Lazify remaining route modules
- Deferred startup imports in:
  - `src/fluctara/api/v1/cymatics.py`
  - `src/fluctara/api/v1/immersive.py`
  - `src/fluctara/api/v1/mobile.py`
  - `src/fluctara/api/v1/voiceai.py`
  - `src/fluctara/api/v1/advancedai.py`
  - `src/fluctara/api/v1/crossmodal.py`
- `advancedai.py` now uses a local request enum for coaching style and converts to engine `CoachingStyle` only inside the chat handler
- **DONE**

## Task 2: Lazify remaining device/metabolic startup path
- Deferred websocket device imports in `src/fluctara/ws/devices.py`
- Reworked `src/fluctara/api/v1/cgp.py` so CGP, spaceweather alerts, group sessions, education, knowledge, coach, and CGM helpers initialize on first use instead of at module import time
- Removed eager singleton construction for `GroupSessionManager`, `EducationalEngine`, `KnowledgeBase`, `BrainCoach`, and `CGMReportEngine`
- **DONE**

## Task 3: Extend startup regressions
- Added subprocess-based lazy-import regression coverage in `tests/unit/test_startup.py` for:
  - cymatics
  - immersive
  - mobile
  - voiceai
  - advancedai
  - crossmodal
  - websocket devices
  - CGP helper stacks
- **DONE**

## Verification
- `python -m pytest tests/unit/test_startup.py -q` → 19 passed
- `python -m pytest tests/integration/test_api_coverage.py -q -k "TestImmersive or TestMobile or TestCymatics"` → 17 passed
- `python -m pytest tests/integration/test_final_routes.py -q -k "TestImmersiveRoutes or TestMobileRoutes or TestMobileGaps"` → 9 passed
- `python -m pytest tests/integration/test_api_coverage.py -q -k "TestVoiceAI or TestAdvancedAI or TestCrossmodal"` → 20 passed
- `python -m pytest tests/integration/test_final_routes.py -q -k "TestVoiceAIRoutes or TestAdvancedAIRoutes or TestCrossmodalRoutes or TestCrossmodalGaps"` → 9 passed
- `python -m pytest tests/integration/test_ws_devices.py -q` → 4 passed
- `python -m pytest tests/unit/test_websocket_handlers.py -q -k "TestWSDevices"` → 6 passed
- `python -m pytest tests/integration/test_api_coverage.py -q -k "TestCGP"` → 3 passed
- `python -m pytest tests/integration/test_final_routes.py -q -k "TestCGPRoutes"` → 1 passed

## Profiling Notes
- Filtered `python -X importtime -c "from fluctara.server import create_app; create_app()"` snapshot improved from roughly `15.757s total` on `fluctara.server` before this continuation batch to `2.650s total` after it
- The previous dominant route-engine hotspots (`voiceai`, device/metabolic stack, CGP helper stack) no longer dominate startup in the import trace
- Current remaining visible startup costs are much smaller and more scattered (`temporal`, `db`, middleware, a few ORM modules)
