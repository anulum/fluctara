Configuration
=============

Fluctara uses a minimal configuration approach with sensible defaults.
Most settings are configured at server startup or via API endpoints at
runtime.

Environment Variables
----------------------

.. list-table::
   :header-rows: 1
   :widths: 30 20 50

   * - Variable
     - Default
     - Description
   * - ``DATABASE_URL``
     - ``sqlite:///fluctara.db``
     - SQLAlchemy database connection string. Set to
       ``postgresql://...`` for production. Leave unset for in-memory
       operation.
   * - ``CORS_ORIGINS``
     - ``*``
     - Comma-separated list of allowed CORS origins
   * - ``HOST``
     - ``0.0.0.0``
     - Server bind address
   * - ``PORT``
     - ``8000``
     - Server bind port

Database Configuration
-----------------------

**In-memory (default):** No configuration needed. ORM engines use
the ``GenericStore`` table with a SQLite database file (or fully
in-memory if no ``DATABASE_URL`` is set).

**SQLite (development):**

.. code-block:: bash

   export DATABASE_URL="sqlite:///fluctara.db"

**PostgreSQL (production):**

.. code-block:: bash

   export DATABASE_URL="postgresql://user:pass@host:5432/fluctara"

After setting the database URL, run migrations:

.. code-block:: bash

   cd src/fluctara/db
   alembic upgrade head

Middleware Defaults
--------------------

These are currently hardcoded in ``create_app()`` and will be
configurable in a future release:

.. list-table::
   :header-rows: 1
   :widths: 30 20 50

   * - Setting
     - Default
     - Description
   * - Rate limit
     - 30 req/60s
     - Applied to ``/api/v1/audio/*`` endpoints
   * - Body size limit
     - 1 MB
     - Maximum request body size
   * - HSTS
     - Enabled
     - Strict-Transport-Security header
   * - Security headers
     - Full set
     - X-Frame-Options, CSP, X-Content-Type-Options

Audio Defaults
---------------

.. list-table::
   :header-rows: 1
   :widths: 30 20 50

   * - Setting
     - Default
     - Description
   * - Sample rate
     - 44100 Hz
     - CD-quality audio output
   * - Bit depth
     - 16-bit
     - WAV output format
   * - Carrier frequency
     - 400 Hz
     - Default binaural carrier
   * - Beat frequency
     - 10 Hz
     - Default binaural beat (alpha)
   * - Noise amplitude
     - 0.15
     - Default noise mix level

EVS Configuration
------------------

EVS parameters are configurable per-session via the API:

.. code-block:: bash

   curl -X PUT http://localhost:8000/api/v1/evs/config \
     -H "Content-Type: application/json" \
     -d '{
       "sample_rate": 256,
       "window_size": 5.0,
       "fft_window": 2048,
       "update_interval_ms": 500,
       "artifact_threshold_uv": 150
     }'

See :doc:`../theory/evs` for parameter descriptions.
