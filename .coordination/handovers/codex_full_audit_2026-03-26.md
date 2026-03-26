# Codex Full Audit Handover — 2026-03-26

**From:** Arcane Sapience (Claude)
**To:** Codex
**Scope:** Full codebase audit of Fluctara engine (`C:\fluctara`) and web platform (`C:\fluctara.com`)

---

## Why This Audit

All 12 roadmap phases (U through AF) were marked complete in a single session. That pace raises the question: is everything actually wired correctly, or are there dangling stubs, broken imports, dead code, or silent failures? Your job is to verify — with zero trust in prior claims.

---

## Codebase Metrics

| Metric | Value |
|--------|-------|
| Python source files | 325 |
| Python source LOC | 44,112 |
| Test files | 135 |
| Test LOC | 16,841 |
| Tests collected (pytest) | 1,572 |
| API route files | 63 |
| REST routers registered | 68 |
| WebSocket routers | 7 |
| Alembic migrations | 3 |
| ORM models | 17 (models.py) |
| Rust crates | 11 (fluctara-rs/) |
| SvelteKit pages | 9 routes |
| SvelteKit components | ~30 |
| Git commits | 119 |

---

## Audit Checklist

### 1. IMPORT INTEGRITY

Every module in `src/fluctara/` should be importable without error. This is the most critical check.

```bash
cd C:\fluctara
python -c "
import importlib, pathlib, sys
fails = []
for p in sorted(pathlib.Path('src/fluctara').rglob('*.py')):
    if '__pycache__' in str(p) or p.name == '__init__.py':
        continue
    mod = str(p).replace('src/', '').replace('\\\\', '/').replace('/', '.').removesuffix('.py')
    try:
        importlib.import_module(mod)
    except Exception as e:
        fails.append((mod, str(e)))
print(f'{len(fails)} import failures')
for m, e in fails:
    print(f'  FAIL: {m} — {e}')
"
```

If any module fails to import, that module is effectively dead code.

### 2. ROUTER WIRING

`src/fluctara/api/v1/registry.py` declares 68 REST + 7 WS routers. Verify:

- **Every LazyRouter module path resolves** — no typos, no missing files
- **Every router has actual endpoints** — check each `.py` has `@router.get/post/...` decorators
- **No orphaned route files** — every `.py` in `api/v1/` that defines a `router` should be registered in `registry.py`
- **No duplicate route prefixes** — two routers with the same prefix silently shadow each other

```bash
# List all registered module paths
grep -oP 'LazyRouter\("([^"]+)"' src/fluctara/api/v1/registry.py | sort

# List all files that define a router
grep -rl "^router = APIRouter" src/fluctara/api/v1/*.py | sort

# Compare the two lists for mismatches
```

### 3. ORM MODEL vs MIGRATION DRIFT

`src/fluctara/db/models.py` defines the Python models. The 3 Alembic migrations define the SQL schema. These can drift.

Check:
- **Every model in models.py has a corresponding table in migrations** — especially `QuestionnaireResponseRecord` (added in migration `c3d4e5f6a7b8`)
- **Column types match** — e.g., `Mapped[bool]` in Python should be `sa.Boolean` in migration
- **Profile model has 10 personalization columns** added in Phase V: `dosha`, `experience_level`, `sound_sensitivity`, `has_epilepsy`, `has_pacemaker`, `has_heart_condition`, `is_pregnant`, `has_psychiatric_condition`, `goals_json`, `onboarding_completed`
- **ForeignKey references are consistent** — `ondelete` behavior matches between model and migration
- **Run `alembic check`** to verify head matches models (may need `pip install fluctara[all]` first)

Migration files:
- `src/fluctara/db/migrations/versions/882bcf62f48f_initial_schema_16_models.py`
- `src/fluctara/db/migrations/versions/a1b2c3d4e5f6_add_generic_store.py`
- `src/fluctara/db/migrations/versions/c3d4e5f6a7b8_phase_v_personalization.py`

### 4. ENGINE ↔ ORM WIRING

Many modules follow the pattern: `engine.py` (in-memory logic) + `orm_engine.py` (DB-backed wrapper). Verify:

- **ORM engines delegate to their base engines** — not re-implementing logic
- **ORM engines import from the correct models** — not stale references
- **API routes inject the ORM variant via `Depends(get_db)`** — not the in-memory one

Modules that were wired to DB in Phase V (verify these specifically):
- `api/v1/presets.py` → should use `ORMPresetManager` (not `PresetManager`)
- `api/v1/personalization.py` → should use `ORMQuestionnaireManager` (not `QuestionnaireManager`)
- `api/v1/onboarding.py` → should use `process_and_persist_onboarding` (not `process_onboarding`)

### 5. TEST COVERAGE GAPS

1,572 tests exist but distribution may be uneven. Check:

- **Which modules have zero test files?** Run:
  ```bash
  for d in src/fluctara/*/; do
    mod=$(basename "$d")
    tests=$(find tests -name "*${mod}*" -o -name "*$(echo $mod | tr _ -)*" 2>/dev/null | wc -l)
    [ "$tests" -eq 0 ] && echo "NO TESTS: $mod"
  done
  ```
- **Are all 1,572 tests actually running?** Check for `@pytest.mark.skip`, `pytest.skip()`, or tests that pass trivially (empty test bodies, `assert True`)
- **Are there test files that import deprecated/renamed modules?** The Phase V changes renamed some imports — old test files may reference stale paths
- **Coverage: does `pytest --cov=fluctara` reach 90%?** The `pyproject.toml` sets `fail_under = 90`

### 6. ANTI-SLOP CODE AUDIT

Per the monorepo Anti-Slop Policy, scan for:

- **Narration comments** — comments that restate what the code does instead of citing sources or noting non-obvious behavior
- **Buzzword naming** — classes/functions named for aspiration rather than behavior (e.g., `SmartEngine`, `RobustHandler`, `IntelligentOptimizer`)
- **Copy-paste duplication** — same 3+ lines appearing in multiple files
- **Sourceless magic numbers** — numeric literals without named constants or paper citations
- **Dead code** — functions/classes never called from any other module
- **Trivial wrappers** — functions that only call one other function with the same args

Focus areas (highest risk of slop from rapid development):
- `protocols/adaptive.py` (new this session)
- `clinical/hl7.py` (new this session)
- `clinicalvalidation/export.py` (new this session)
- `intelligence/session_predictor.py` (new this session)
- `intelligence/correlation.py` (new this session)
- `intelligence/sensor_fusion.py` (new this session)

### 7. COPYRIGHT HEADERS

Every `.py` and `.rs` file must have the 6-line header:
```python
# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
```

Check:
```bash
find src/fluctara -name "*.py" ! -name "__init__.py" ! -path "*__pycache__*" | while read f; do
  head -1 "$f" | grep -q "Fluctara Engine" || echo "MISSING HEADER: $f"
done
```

Note: Some `__init__.py` files have a 1-line `# License:` shorthand — that's accepted. But non-init files must have the full 6-line header.

### 8. DEPENDENCY AUDIT

Read `pyproject.toml`. Verify:
- **Core deps** (fastapi, uvicorn, pydantic, numpy) are version-pinned with minimum floor
- **Optional deps** (`[all]` group) include sqlalchemy, alembic — needed for ORM features
- **Dev deps** include ruff, mypy, pytest, pytest-cov
- **No unused deps** — every listed dependency is actually imported somewhere
- **No missing deps** — every import in source resolves to an installed or optional package
- **ruff config** matches what was enforced this session (line-length 100, select E,F,W,I,UP,B,SIM)

### 9. LINT & TYPE CHECK

```bash
cd C:\fluctara
ruff check src/ tests/
ruff format --check src/ tests/
mypy src/fluctara --ignore-missing-imports
```

All three should pass clean. If mypy has errors, report them but don't fix — we'll decide which are real.

### 10. SERVER STARTUP

Verify the app actually starts:

```bash
cd C:\fluctara
python -c "from fluctara.server import create_app; app = create_app(); print(f'Routes: {len(app.routes)}')"
```

This exercises the entire lazy-loading chain. If any router fails to load, this crashes.

### 11. RUST CRATE INTEGRITY

The Rust workspace is at `fluctara-rs/`. Check:

```bash
cd C:\fluctara\fluctara-rs
cargo check 2>&1 | tail -5
cargo test 2>&1 | tail -5
cargo clippy -- -D warnings 2>&1 | tail -10
```

If Rust toolchain isn't installed, note it and skip.

### 12. FRONTEND AUDIT (fluctara.com)

Location: `C:\fluctara.com`

- **Type check:** `npx svelte-check --tsconfig ./tsconfig.json` — should be 0 errors, 0 warnings
- **Build:** `npx vite build` — should succeed
- **Dead components:** any `.svelte` file not imported by any route or other component
- **API type alignment:** `src/lib/types/api.ts` defines TypeScript interfaces. Do they match the actual Python Pydantic models?
- **Accessibility:** check new components for ARIA attributes (MetricTile, BandChart, billing page)
- **Light theme:** verify `[data-theme='light']` CSS variables have sufficient contrast (WCAG AA = 4.5:1 for text)

### 13. CROSS-REPO CONSISTENCY

The two repos must agree on:
- **API endpoint paths** — frontend `endpoints.ts` calls paths that backend `registry.py` registers
- **Data shapes** — TypeScript `Session` interface matches Python `EntSession` ORM model
- **Auth flow** — frontend stores token in `localStorage`, backend expects `Authorization: Bearer <token>` in middleware

### 14. DOCUMENTATION ACCURACY

- `ROADMAP.md` claims all phases complete. Verify the "Feature Count" table matches reality (module count, endpoint count, test count)
- `CLAUDE.md` states `docs/site/` deploys to fluctara.com via GitHub Pages. Does that directory exist and contain an `index.html`?
- `ARCHITECTURE.md` — does it reflect current module layout?
- Sphinx docs at `docs/` — are they buildable? (`cd docs && make html`)

### 15. SECURITY REVIEW

- **Auth middleware** (`middleware/auth.py`): Does it properly reject invalid tokens on all non-exempt paths?
- **Input validation** (`middleware/input_validator.py`): Are the XSS/SQLi regex patterns catching real attacks? Try adversarial payloads.
- **Rate limiter** (`middleware/rate_limiter.py`): Is the per-IP sliding window actually limiting? Does it respect X-Forwarded-For without allowing spoofing?
- **Security headers** (`middleware/security_headers.py`): CSP policy — is `unsafe-inline` for styles acceptable? Should `script-src` be tighter?
- **HIPAA/GDPR** (`privacy/engine.py`): Is PII anonymization actually irreversible? Is audit logging comprehensive?

### 16. DATABASE INTEGRITY

- **SQLite concurrent access**: `check_same_thread=False` is set — is this safe under uvicorn workers?
- **Foreign key enforcement**: SQLite needs `PRAGMA foreign_keys=ON` per connection. Is this applied in production (not just tests)?
- **Session lifecycle**: `get_db()` generator in `db/deps.py` — does it properly close sessions in all error paths?

### 17. PERFORMANCE CONCERNS

- **Server startup**: How long does `create_app()` take with 68 lazy routers? Measure with `time python -c "from fluctara.server import create_app; create_app()"`.
- **Singleton leaks**: Many modules use module-level `_engine = None` singletons. Do these leak memory under long-running processes?
- **In-memory engines with DB wrappers**: The ORM wrappers create new in-memory engines per request. Is state being properly isolated?

---

## Files Created/Modified This Session (audit priority)

These files were written rapidly and need closest scrutiny:

### New files (fluctara engine)
| File | LOC | Purpose |
|------|-----|---------|
| `src/fluctara/platform/orm_presets.py` | 138 | DB-backed preset manager |
| `src/fluctara/platform/orm_onboarding.py` | 61 | Onboarding → Profile persistence |
| `src/fluctara/personalization/orm_questionnaire.py` | 130 | DB-backed questionnaire responses |
| `src/fluctara/db/migrations/versions/c3d4e5f6a7b8_*.py` | 75 | Alembic migration (Phase V) |
| `src/fluctara/protocols/adaptive.py` | 280 | Adaptive protocol engine |
| `src/fluctara/clinicalvalidation/export.py` | 200 | EDF+ header, BIDS metadata, consent |
| `src/fluctara/clinical/hl7.py` | 175 | HL7 v2.5 message builders |
| `src/fluctara/intelligence/session_predictor.py` | 210 | Online-learning EVS predictor |
| `src/fluctara/intelligence/correlation.py` | 175 | Cross-metric correlation engine |
| `src/fluctara/intelligence/sensor_fusion.py` | 135 | Multi-sensor biometric fusion |
| `tests/unit/test_phase_v_persistence.py` | 240 | 17 tests |
| `tests/unit/test_phase_w.py` | 350 | 39 tests |
| `tests/unit/test_phase_x.py` | 260 | 26 tests |

### Modified files (fluctara engine)
| File | Change |
|------|--------|
| `src/fluctara/db/models.py` | +10 Profile columns, +QuestionnaireResponseRecord model |
| `src/fluctara/db/__init__.py` | Export QuestionnaireResponseRecord |
| `src/fluctara/api/v1/presets.py` | Full rewrite: in-memory → ORM |
| `src/fluctara/api/v1/personalization.py` | Questionnaire endpoints → ORM |
| `src/fluctara/api/v1/onboarding.py` | process → process_and_persist |
| `src/fluctara/clinical/cognitive_battery.py` | +5 test types (Stroop, N-Back, Clock, ADAS-Cog, CDR-SB) |
| `ROADMAP.md` | Phase completion table + updated feature counts |

### New files (fluctara.com frontend)
| File | Purpose |
|------|---------|
| `src/app.css` | Light theme, responsive, a11y (full rewrite) |
| `src/lib/components/layout/Header.svelte` | Theme toggle (full rewrite) |
| `src/lib/components/layout/Sidebar.svelte` | Mobile hamburger + new nav links (full rewrite) |
| `src/lib/components/layout/AppShell.svelte` | Skip-link, responsive margin |
| `src/lib/components/biometrics/MetricTile.svelte` | New component |
| `src/lib/components/biometrics/BandChart.svelte` | New component |
| `src/routes/app/biometrics/+page.svelte` | New page |
| `src/routes/app/billing/+page.svelte` | New page |

---

## How to Run the Audit

```bash
# 1. Engine tests (should be 1572 collected, 1570 passed, 2 skipped)
cd C:\fluctara
python -m pytest tests/ -v --tb=short 2>&1 | tee audit_tests.log

# 2. Lint
ruff check src/ tests/ 2>&1 | tee audit_lint.log
ruff format --check src/ tests/ 2>&1 | tee audit_format.log

# 3. Import check
python -c "from fluctara.server import create_app; app = create_app(); print(f'{len(app.routes)} routes loaded')"

# 4. Frontend
cd C:\fluctara.com
npx svelte-check --tsconfig ./tsconfig.json 2>&1 | tee audit_svelte.log
npx vite build 2>&1 | tee audit_build.log

# 5. Coverage (long — ~8 min)
cd C:\fluctara
python -m pytest tests/ --cov=fluctara --cov-report=term-missing 2>&1 | tee audit_coverage.log
```

---

## Expected Output

- Session log: `C:\fluctara\.coordination\sessions\codex_audit_2026-03-26.md`
- Prefix findings with severity: `CRITICAL`, `HIGH`, `MEDIUM`, `LOW`, `INFO`
- Group by audit section number (1–17)
- For each finding: file path, line number, what's wrong, suggested fix

---

## Do Not

- Push to remote
- Delete any files
- Modify code (report only — fixes come after review)
- Make assumptions about code you haven't read
- Trust that "1,572 tests pass" means everything works — tests can be tautological
