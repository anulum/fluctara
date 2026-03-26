# Codex Audit Session Log — 2026-03-26

Scope:
- Backend repo: `C:\fluctara`
- Frontend repo: `C:\fluctara.com`
- Rust workspace: `C:\fluctara\fluctara-rs`

Command summary:
- `python -c "from fluctara.server import create_app; app = create_app(); print(f'Routes: {len(app.routes)}')"` -> `Routes: 748`
- import sweep of `src/fluctara/**/*.py` -> `1` failure (`fluctara.db.migrations.env`)
- `ruff check src tests` -> failed (`9` findings)
- `ruff format --check src tests` -> failed (`5` files would reformat)
- `mypy src/fluctara --ignore-missing-imports` -> failed (`2177` errors in `234` files)
- `python -m pytest tests -q` -> `1570 passed, 2 skipped, 2 warnings`
- `python -m pytest tests --cov=fluctara --cov-report=term` -> failed (`77.33%`, below `fail_under = 90`)
- `alembic check` -> failed (`Target database is not up to date`)
- `npx svelte-check --tsconfig ./tsconfig.json` -> `0 errors, 0 warnings`
- `npx vite build` -> passed
- `cargo check` -> passed with warnings
- `cargo test` -> passed
- `cargo clippy -- -D warnings` -> failed

Overall assessment:
- Runtime startup is not the main problem. `create_app()` loads successfully.
- The major failures are hidden behind test design and environment drift:
  1. global auth is not mounted at all,
  2. the default SQLite database is partially out of sync with the ORM,
  3. backend quality gates are not clean despite docs claiming they are,
  4. the active frontend contract does not match the backend response shapes.

## 1. Import Integrity

- `MEDIUM` — `C:\fluctara\src\fluctara\db\migrations\env.py:11`
  What is wrong: `config = context.config` runs at import time. Importing `fluctara.db.migrations.env` outside an Alembic run raises `AttributeError: module 'alembic.context' has no attribute 'config'`.
  Suggested fix: guard side effects behind an Alembic runtime entrypoint, or explicitly exempt `env.py` from the repo-wide "all modules import" contract.

## 2. Router Wiring

- `INFO` — `C:\fluctara\src\fluctara\api\v1\registry.py:21`
  What is wrong: the codebase has `67` registered REST routers and `7` registered WS routers, not `68 REST + 7 WS` as stated in the handover.
  Suggested fix: update the handover/docs count. The registry itself is internally consistent: `67` registered REST routers matched `67` discovered `APIRouter` definitions, with no orphan routers, no duplicate prefixes, and no zero-route routers.

## 3. ORM vs Migration Drift

- `CRITICAL` — `C:\fluctara\src\fluctara\db\models.py:59`, `C:\fluctara\alembic.ini:3`, `C:\fluctara\src\fluctara\platform\orm_onboarding.py:28`
  What is wrong: the configured production DB file (`sqlite:///fluctara.db`) is partially out of date. `Profile` expects Phase V columns such as `dosha`, `experience_level`, `goals_json`, and `onboarding_completed` (`models.py:72-81`), but the actual `profiles` table in `fluctara.db` is missing them. A read-only ORM query on `Profile` fails with `sqlite3.OperationalError: no such column: profiles.dosha`.
  Suggested fix: apply/stamp the Alembic head to `fluctara.db`, stop relying on implicit `create_all()` for persistent databases, and add a startup sanity check that the configured DB revision is at head.

- `HIGH` — `C:\fluctara\alembic.ini:1`
  What is wrong: `alembic check` fails with `Target database is not up to date`, and the `alembic_version` table in `fluctara.db` exists but is empty.
  Suggested fix: migrate or stamp the existing database explicitly; an empty revision table should be treated as an invalid state.

## 4. Engine ↔ ORM Wiring

- `HIGH` — `C:\fluctara\src\fluctara\api\v1\onboarding.py:40`
  What is wrong: the onboarding route does call `process_and_persist_onboarding`, but it drops all requested goals before persistence. `g in UserGoal.__members__.values()` compares request strings to enum objects, so `profile.goals` is always empty.
  Suggested fix: validate against enum values, for example `UserGoal(g)` inside a `try/except`, or compare against `{goal.value for goal in UserGoal}`.

- `LOW` — `C:\fluctara\src\fluctara\api\v1\personalization.py:18`
  What is wrong: `ORMSCIPEngine` is imported and `_engine()` is defined, but no route uses it. The active personalization flow still uses the module-level in-memory `PersonalizationEngine`.
  Suggested fix: either wire the ORM-backed engine into routes that need persistence/history, or remove the dead dependency/helper.

## 5. Test Coverage Gaps

- `MEDIUM` — `C:\fluctara\pyproject.toml:85`
  What is wrong: the project requires `fail_under = 90`, but the real coverage run finished at `77.33%`.
  Suggested fix: stop advertising a passing 90% gate until the actual suite reaches it, or lower the configured threshold to match reality.

- `MEDIUM` — `C:\fluctara\src\fluctara\platform\orm_presets.py:34`, `C:\fluctara\src\fluctara\platform\orm_onboarding.py:19`, `C:\fluctara\src\fluctara\protocols\adaptive.py:125`, `C:\fluctara\src\fluctara\intelligence\correlation.py:74`
  What is wrong: several handover-priority files are under-covered even in the targeted coverage report: `orm_presets.py` `74%`, `orm_onboarding.py` `79%`, `adaptive.py` `81%`, `correlation.py` `84%`.
  Suggested fix: add behavior-level tests for unhappy paths and persistence-backed flows, not just nominal engine behavior.

- `LOW` — heuristic scan of `src/fluctara/*` vs `tests/`
  What is wrong: direct-name matching found no obvious dedicated test files for `collaboration`, `expansion`, `hardwarev2`, `mobile`, `visualization`, `voiceai`, `webxr`, and `wellnessai`.
  Suggested fix: add explicit module-level test coverage, or document that coverage is indirect and enforce it with per-file thresholds.

## 6. Anti-Slop Audit

- `LOW` — `C:\fluctara\src\fluctara\api\v1\personalization.py:40`
  What is wrong: `_engine()` is dead code. It returns `ORMSCIPEngine`, but nothing calls it.
  Suggested fix: remove it or wire it.

- `LOW` — `C:\fluctara\src\fluctara\api\v1\evs.py:47`
  What is wrong: `HistoryRequest` is defined but unused.
  Suggested fix: remove it or use it in an endpoint.

- `LOW` — `C:\fluctara.com\src\lib\api\__tests__\endpoints.test.ts:3`
  What is wrong: the frontend endpoint tests only assert that wrapper functions call mocked client methods with hard-coded strings. They do not validate response shapes against the backend, so they are close to tautological.
  Suggested fix: add contract tests against backend fixtures or shared schema snapshots.

## 7. Copyright Headers

- `MEDIUM` — missing Python 6-line header:
  - `C:\fluctara\src\fluctara\server.py:1`
  - `C:\fluctara\src\fluctara\api\v1\cgp.py:1`
  - `C:\fluctara\src\fluctara\api\v1\registry.py:1`
  - `C:\fluctara\src\fluctara\db\migrations\env.py:1`
  - `C:\fluctara\src\fluctara\db\migrations\versions\882bcf62f48f_initial_schema_16_models.py:1`
  Suggested fix: apply the full 6-line header to all non-`__init__` Python source files.

- `MEDIUM` — `28` tracked Rust source/bench files are missing the required header, including:
  - `C:\fluctara\fluctara-rs\crates\fluctara-consciousness\src\lib.rs:1`
  - `C:\fluctara\fluctara-rs\crates\fluctara-core\src\lib.rs:1`
  - `C:\fluctara\fluctara-rs\crates\fluctara-physics\src\lib.rs:1`
  - `C:\fluctara\fluctara-rs\crates\fluctara-python\src\lib.rs:1`
  - `C:\fluctara\fluctara-rs\crates\fluctara-ssgf\src\lib.rs:1`
  - `C:\fluctara\fluctara-rs\crates\fluctara-types\src\lib.rs:1`
  Suggested fix: apply the header policy consistently to tracked `.rs` files and benches.

## 8. Dependency Audit

- `MEDIUM` — `C:\fluctara\pyproject.toml:46`, `C:\fluctara\docs\sphinx\conf.py:1`
  What is wrong: Sphinx documentation sources exist, but `python -m sphinx -b html . _build/html` fails with `No module named sphinx`, and `sphinx` is not declared in `pyproject.toml` dev dependencies.
  Suggested fix: add `sphinx` and any theme/plugins to dev/docs dependencies, or document docs build as an external prerequisite.

- `INFO` — dependency presence probe
  What is right: the main declared runtime/optional packages resolved in this environment: `fastapi`, `uvicorn`, `pydantic`, `numpy`, `sqlalchemy`, `alembic`, `httpx`, `websockets`, `bleak`, `brainflow`, `scipy`, `soundfile`.

## 9. Lint + Type Check

- `MEDIUM` — `C:\fluctara\pyproject.toml:79`
  What is wrong: `mypy` is configured with `strict = true`, but the actual run reports `2177` errors in `234` files.
  Suggested fix: either reduce the advertised strictness or treat typing cleanup as a real backlog before calling the codebase type-clean.

- `MEDIUM` — `C:\fluctara\pyproject.toml:65`
  What is wrong: `ruff check` is not clean and `ruff format --check` is not clean. The immediate failures are in tests, not migrations.
  Suggested fix: run the documented tooling before marking a phase complete; do not treat test-file lint debt as acceptable noise if the policy says clean.

## 10. Server Startup

- `INFO` — `C:\fluctara\src\fluctara\server.py:23`
  What is right: `create_app()` succeeds and loads all lazy routers without crashing.

## 11. Rust Crates

- `MEDIUM` — `C:\fluctara\fluctara-rs\crates\fluctara-signal\src\edf.rs:10`, `C:\fluctara\fluctara-rs\crates\fluctara-signal\src\voice_analysis.rs:10`, `C:\fluctara\fluctara-rs\crates\fluctara-audio\src\cymatics.rs:54`, `C:\fluctara\fluctara-rs\crates\fluctara-signal\src\correlation.rs:49`
  What is wrong: `cargo check` and `cargo test` pass, but `cargo clippy -- -D warnings` fails on unused imports, an unused variable, and a `needless_range_loop`.
  Suggested fix: fix the four reported issues and rerun clippy before claiming zero-warning Rust hygiene.

## 12. Frontend

- `HIGH` — `C:\fluctara.com\src\lib\api\endpoints.ts:31`, `C:\fluctara.com\src\lib\types\api.ts:14`, `C:\fluctara.com\src\lib\stores\protocols.svelte.ts:12`, `C:\fluctara\src\fluctara\api\v1\entrainment.py:52`
  What is wrong: the active frontend protocol store expects `entrainmentApi.protocols()` to return `Protocol[]`, but the backend returns `{"protocols": [...]}`. The element shape also diverges: frontend expects `description` and `ProtocolPhase[]`, while the backend returns a phase count and no description.
  Suggested fix: either change the backend contract to match the frontend types, or normalize the backend envelope/shape in the frontend client before it reaches stores/components.

- `HIGH` — `C:\fluctara.com\src\lib\api\endpoints.ts:36`, `C:\fluctara\src\fluctara\api\v1\entrainment.py:112`
  What is wrong: the frontend defines `/api/v1/entrainment/snapshot`, `/pause`, `/resume`, and `/stop` without `/{session_id}`, but the backend only exposes `"/snapshot/{session_id}"`, `"/pause/{session_id}"`, `"/resume/{session_id}"`, and `"/stop/{session_id}"`.
  Suggested fix: align path templates on one side or the other.

- `MEDIUM` — `C:\fluctara.com\src\lib\api\endpoints.ts:27`
  What is wrong: `authApi.updatePreferences()` sends `prefs` directly and types the response as `User`, but the backend expects `{"preferences": ...}` and returns only `{"preferences": ...}`.
  Suggested fix: send the correct request body and change the return type to the actual backend shape.

- `LOW` — `C:\fluctara.com\src\app.css:41`
  What is wrong: the light theme uses colors that fail WCAG AA for normal text. Measured contrast against white:
    - `--text-muted` (`#9ca3af`) -> `2.54:1`
    - `--accent-cyan` (`#0891b2`) -> `3.68:1`
  Suggested fix: darken the muted and cyan text colors, or restrict them to large/decorative use only.

- `LOW` — `C:\fluctara.com\src\lib\components\ui\Modal.svelte:1`
  What is wrong: import-graph scan found no inbound imports for this component.
  Suggested fix: delete it if obsolete, or integrate it into a real route/component.

## 13. Cross-Repo Consistency

- `HIGH` — `C:\fluctara.com\src\lib\api\endpoints.ts:31`, `C:\fluctara\src\fluctara\api\v1\entrainment.py:52`
  What is wrong: endpoint paths and response shapes do not match between the Svelte app and the backend. This is an actual contract mismatch on active UI paths, not a theoretical docs issue.
  Suggested fix: generate shared API types from OpenAPI or centralize endpoint definitions in a single source of truth.

- `MEDIUM` — `C:\fluctara.com\src\lib\types\api.ts:36`, `C:\fluctara\src\fluctara\db\models.py:88`, `C:\fluctara\src\fluctara\api\v1\sessions.py:15`, `C:\fluctara\src\fluctara\db\sessions.py:14`
  What is wrong: the frontend `Session` type matches the standalone `SessionStore` shape, while the ORM `EntSession` model is a separate persistence surface. The codebase is split between a raw SQLite session store and ORM-backed session records.
  Suggested fix: consolidate on one persistence model or document the distinction clearly.

- `INFO` — `C:\fluctara.com\src\lib\stores\auth.svelte.ts:1`
  What is right: the frontend stores a bearer token in `localStorage` and sends `Authorization: Bearer <token>`, which is compatible with backend expectations.

## 14. Documentation Accuracy

- `LOW` — `C:\fluctara\ROADMAP.md:458`
  What is wrong: `ROADMAP.md` says `280+` Python modules and `7` frontend pages. The actual counts observed were `259` non-`__init__` Python modules and `10` Svelte `+page.svelte` routes.
  Suggested fix: update the count table from measured values instead of session estimates.

- `LOW` — `C:\fluctara\ARCHITECTURE.md:22`
  What is wrong: `ARCHITECTURE.md` says `src/fluctara/` is `60+ modules`, `api/v1/` has `748 REST endpoints`, `db/` has `16 models`, and `ws/` has `7 WebSocket endpoints`. Actual observed values do not match those labels cleanly.
  Suggested fix: replace hand-maintained approximate counts with a generated metrics block or remove volatile counts from the doc.

- `INFO` — `C:\fluctara\CLAUDE.md:9`
  What is right: `docs/site/index.html` does exist, so the GitHub Pages static-site claim is at least structurally plausible.

- `MEDIUM` — `C:\fluctara\docs\sphinx\conf.py:1`, `C:\fluctara\pyproject.toml:46`
  What is wrong: Sphinx docs are present but not buildable in the current project environment because `sphinx` is missing.
  Suggested fix: declare docs dependencies and document the Windows build entrypoint.

## 15. Security Review

- `CRITICAL` — `C:\fluctara\src\fluctara\server.py:30`, `C:\fluctara\src\fluctara\middleware\auth.py:20`
  What is wrong: `AuthMiddleware` exists but is never mounted in `create_app()`. A read-only probe confirmed that `GET /api/v1/presets/builtin` returns `200` without any token, even though the middleware implementation is written to reject non-exempt paths.
  Suggested fix: mount `AuthMiddleware` in `create_app()` with a configured secret, then add integration tests for unauthenticated access to non-exempt routes.

- `HIGH` — `C:\fluctara\src\fluctara\api\v1\presets.py:28`, `C:\fluctara\src\fluctara\platform\orm_presets.py:34`
  What is wrong: presets are not scoped to the authenticated caller. `create_preset()` accepts arbitrary `user_id` from the request body, and `list_presets()` calls `mgr.list_all(cat)` with no user filter, which returns all persisted user presets.
  Suggested fix: derive `user_id` from auth context, never from the request body, and filter preset queries by the authenticated user.

- `HIGH` — `C:\fluctara\src\fluctara\middleware\rate_limiter.py:35`
  What is wrong: rate limiting trusts `X-Forwarded-For` directly. A probe with a 1-request window showed two requests from the same client both succeeded simply by changing the header value.
  Suggested fix: only trust forwarded headers from a known reverse proxy, otherwise use the actual client socket address.

- `MEDIUM` — `C:\fluctara\src\fluctara\middleware\input_validator.py:19`
  What is wrong: the validator catches `<script>` tags and inline event handlers, but it misses classic SQLi payloads such as `"' OR 1=1 --"`.
  Suggested fix: do not rely on keyword regexes for SQLi defense; keep parameterized queries and treat the middleware as a narrow XSS/body-size guard only.

- `MEDIUM` — `C:\fluctara\src\fluctara\privacy\engine.py:146`
  What is wrong: "pseudonymization" uses an unsalted, deterministic 12-hex-character SHA-256 prefix. Low-entropy PII such as dates, emails, and names can be dictionary-reversed, so this is not meaningfully irreversible anonymization.
  Suggested fix: distinguish pseudonymization from anonymization explicitly and use keyed/tokenized irreversible transforms where policy requires anonymity.

## 16. Database Integrity

- `HIGH` — `C:\fluctara\src\fluctara\db\engine.py:18`
  What is wrong: SQLite foreign keys are never enabled. A probe against an in-memory DB showed `PRAGMA foreign_keys = 0`, and inserting a `Profile` row with a nonexistent `user_id` committed successfully.
  Suggested fix: set `PRAGMA foreign_keys=ON` on every SQLite connection via SQLAlchemy events.

- `MEDIUM` — `C:\fluctara\src\fluctara\db\engine.py:21`
  What is wrong: `check_same_thread=False` is enabled for SQLite without any additional serialization or operational guardrails.
  Suggested fix: document the concurrency model, prefer one connection per thread/request, and avoid presenting this as safe-by-default for multi-worker production use.

- `INFO` — `C:\fluctara\src\fluctara\db\deps.py:13`
  What is right: `get_db()` closes sessions in a `finally` block, so the dependency lifecycle itself is sound.

## 17. Performance

- `MEDIUM` — `C:\fluctara\src\fluctara\server.py:23`
  What is wrong: local cold-start timing for `create_app()` was approximately `9.684s`, which is high for a FastAPI app factory.
  Suggested fix: profile import-heavy routers and defer more expensive initialization until first use or background startup tasks.

- `MEDIUM` — `C:\fluctara\src\fluctara\api\v1\biometrics.py:13`, `C:\fluctara\src\fluctara\api\v1\evs.py:15`, `C:\fluctara\src\fluctara\api\v1\entrainment.py:13`
  What is wrong: multiple APIs keep mutable module-level singleton state (`_bio_engine`, `_loop_engine`, `_engine`, `_sessions`). That state is shared across users within a process and is not request-isolated.
  Suggested fix: move long-lived state into explicit stores keyed by authenticated user/session, or make the shared-state design an intentional, documented server-side service.

## Appendix: Commands Used

- backend startup/import/router checks
- backend lint/type/test/coverage/Alembic checks
- backend SQLite schema/runtime probes
- frontend `svelte-check`, `vite build`, import-graph scan, contrast calculation
- Rust `cargo check`, `cargo test`, `cargo clippy -- -D warnings`
