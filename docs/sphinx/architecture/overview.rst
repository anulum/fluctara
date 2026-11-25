System Overview
===============

Fluctara is a dual-language system: **Rust** handles all numerical
computation (audio synthesis, signal processing, SCPN physics),
while **Python** provides the API layer, device integrations, and
orchestration logic. The two are bridged via PyO3/maturin.

.. list-table:: System Statistics
   :widths: 30 70

   * - Python files
     - Python modules across domain packages (current counts: README status line)
   * - Rust crates
     - Workspace in ``fluctara-rs/`` (current count: README status line)
   * - API routers
     - REST and WebSocket routers in the lazy registry (current counts: README status line)
   * - Engines
     - ORM-backed persistent stores per domain package
   * - Database models
     - SQLAlchemy tables
   * - Device adapters
     - Catalogued device types (EEG, HRV, fNIRS, CGM, wearables)
   * - Test files
     - Unit, integration and e2e test modules (current counts: README test suite)

Boundary Principle
-------------------

The Rust/Python boundary follows a strict rule: **Rust computes, Python
orchestrates.**

- Rust crates are pure computation — no I/O, no networking, no database
  access. They receive typed inputs and return typed outputs.
- Python handles all I/O: HTTP requests, WebSocket connections, database
  persistence, device communication, file generation.
- The PyO3 bridge (``fluctara-python`` crate) exposes Rust functions as
  importable Python modules via ``maturin develop``.

This separation means the Rust core can be tested independently with
``cargo test``, benchmarked with ``criterion``, and used from non-Python
contexts if needed.

Request Flow
-------------

A typical API request flows through:

1. **FastAPI middleware stack** (security headers → input validation →
   rate limiting → CORS → access logging → request ID injection)
2. **Route handler** in ``src/fluctara/api/v1/<domain>.py`` — validates
   Pydantic request model, calls the appropriate engine
3. **Engine** — either in-memory (``<domain>/engine.py``) or
   ORM-backed (``<domain>/orm_engine.py``). May invoke Rust via the
   PyO3 bridge for computation-heavy operations.
4. **Response** — Pydantic response model serialised to JSON

For real-time streaming, the WebSocket handlers in ``src/fluctara/ws/``
maintain persistent connections with JSON message frames.

Graceful Degradation
---------------------

All external dependencies degrade gracefully when absent:

- **Rust extension not compiled:** Audio synthesis falls back to
  NumPy-based pure-Python generators (slower but functional).
- **Database not configured:** Engines operate in-memory only (data
  is ephemeral, lost on restart).
- **BrainFlow not installed:** EEG device integration is disabled;
  synthetic device adapter provides test data.
- **scipy not installed:** Some signal processing falls back to simpler
  NumPy-only implementations.

This design ensures the system can run in minimal environments (e.g.,
CI, Docker, development laptops) without the full dependency stack.

Package Layout
---------------

The Python package follows domain-driven design. Each domain gets its
own package under ``src/fluctara/``:

::

   src/fluctara/
   ├── server.py              # FastAPI app factory
   ├── config.py              # Runtime configuration
   ├── cli.py                 # CLI entry point
   ├── api/v1/                # API modules (174 Python files)
   │   ├── registry.py        # LazyRouter registry (REST + WS)
   │   ├── auth.py
   │   ├── audio.py
   │   └── ...
   ├── ws/                    # WebSocket handlers (15 files)
   ├── db/                    # SQLAlchemy models + migrations
   ├── middleware/             # Security, rate limiting, CORS
   ├── devices/               # device catalogue and adapters
   ├── <domain>/              # One per domain (60+ packages)
   │   ├── engine.py          # In-memory engine
   │   ├── orm_engine.py      # ORM-backed persistent engine
   │   └── ...
   └── static/                # Landing page assets

Each domain package typically contains:

- ``engine.py`` — stateless or in-memory engine with domain logic
- ``orm_engine.py`` — persistent variant using ``PersistentEngineMixin``
  for transparent database storage via the ``GenericStore`` table. Its
  read-modify-write helpers (``_mutate``, ``_store_if_absent``,
  ``_key_lock``) serialise each entity key on one of 64 process-wide stripe
  locks. Distinct keys can share a stripe, so a stripe lock is a leaf lock: a
  thread that holds one and asks for another gets ``NestedStripeLockError``
  (``src/fluctara/db/persistent.py``) at once, instead of a hang that depends
  on how the two keys hash
- Additional modules as needed (e.g., ``parameters.py``, ``models.py``)

Server Assembly
----------------

``create_app()`` in ``src/fluctara/server.py`` builds the FastAPI
application:

1. Instantiates ``FastAPI`` with project metadata
2. Adds the middleware stack (outermost first):

   - ``SecurityHeadersMiddleware`` — HSTS, X-Frame-Options, CSP
   - ``InputValidatorMiddleware`` — 1 MB body limit
   - ``RateLimiterMiddleware`` — 30 req/60s on ``/api/v1/audio/``
   - ``CORSMiddleware`` — configurable origins
   - ``AccessLogMiddleware``
   - ``RequestIDMiddleware`` — X-Request-ID injection

3. Loads all routers from the lazy registry (see :doc:`lazy-registry`)
4. Adds ``GET /health`` endpoint
5. Mounts static files at ``/static`` if available
