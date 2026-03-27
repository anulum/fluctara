# Session Log — 2026-03-27 (Temporal Startup Lazy Imports)

## Summary

This pass removed the temporal stack from `create_app()` startup without changing temporal endpoint behavior.

Changed files:

- `src/fluctara/api/v1/temporal.py`
  - Deferred `TemporalEngine` and `ORMTemporalEngine` imports into `_get_inmem()` and `_engine()`.
  - Removed the dead trailing `return _engine` line.
- `src/fluctara/temporal/__init__.py`
  - Replaced the eager `TemporalEngine` re-export with a lazy `__getattr__()` export.
  - This prevents `from fluctara.temporal.orm_engine import ORMTemporalEngine` from pulling in `temporal.engine` and NumPy.
- `src/fluctara/temporal/engine.py`
  - Removed eager `numpy` import at module load.
  - Moved template construction behind a cached lazy helper.
  - Cached parsed historical event dates to avoid repeated `datetime.strptime()` work.
  - Kept runtime behavior the same for existing tests.
- `tests/unit/test_startup.py`
  - Added regression coverage proving the temporal route import defers both engine modules.
  - Added regression coverage proving `fluctara.temporal.orm_engine` no longer imports `fluctara.temporal.engine` via package init.

## Measured Result

Before this pass, the startup trace still showed:

- `fluctara.temporal.engine` at roughly `6.760s` cumulative during `create_app()` import profiling on this machine

After this pass:

- `python -X importtime -c "from fluctara.server import create_app; create_app()" | rg "fluctara.temporal"` produced no matches
- The current `fluctara.server` cumulative importtime line is roughly `4.861s`

This is still an importtime signal, not a stable wall-clock benchmark, but the temporal startup hotspot itself is gone.

## Verification

- `python -m pytest tests/unit/test_startup.py -q` -> `21 passed`
- `python -m pytest tests/unit/test_temporal_engine.py tests/unit/test_temporal_immersive.py -q` -> `35 passed`
- `python -m pytest tests/unit/test_remaining_engines.py -q -k "TestTemporalEngine or classify_timescale"` -> `6 passed`
- `python -m pytest tests/integration/test_api_coverage.py -q -k "TestTemporal"` -> `8 passed, 313 deselected`
- `python -m pytest tests/integration/test_final_routes.py -q -k "Temporal"` -> `1 passed, 232 deselected`
- `python -m pytest tests/unit/test_startup.py -q -k "test_mobile_route_import_defers_engine_stack or test_temporal_route_import_defers_engine_stack or test_temporal_orm_import_does_not_pull_signal_engine"` -> `3 passed, 18 deselected`
- `ruff check src/fluctara/api/v1/temporal.py src/fluctara/temporal/__init__.py src/fluctara/temporal/engine.py tests/unit/test_startup.py` -> passed

## Status

- No commit was created in this pass.
- The temporal startup refactor is currently uncommitted in the working tree.
- Pre-existing untracked `.coordination/backups/` and `tests/unit/test_final_coverage.py` were left untouched.

## Next Candidate

If startup work continues, the next obvious measured hotspot is the `fluctara.db.deps` / SQLAlchemy import chain that still lands during route-module import.