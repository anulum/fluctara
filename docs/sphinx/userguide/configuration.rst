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
   * - ``FLUCTARA_DB_PATH``
     - ``fluctara.db``
     - Primary application SQLite database path. In production this should point
       outside the code tree, normally ``/var/lib/fluctara/app.db``.
   * - ``FLUCTARA_AUTH_DB_PATH``
     - ``auth.db`` beside ``FLUCTARA_DB_PATH``
     - Auth and account-security SQLite database path. Users, password hashes,
       MFA state, refresh tokens, and login guard rows are stored here.
   * - ``FLUCTARA_BILLING_DB_PATH``
     - ``billing.db`` beside ``FLUCTARA_DB_PATH``
     - Dedicated billing SQLite database path for subscriptions, checkout
       sessions, invoices, granted-access entitlements, and webhook ledgers.
   * - ``FLUCTARA_CORS_ORIGINS``
     - Fluctara production origins
     - Comma-separated list of allowed CORS origins.
   * - ``FLUCTARA_HOST``
     - ``0.0.0.0``
     - Server bind address.
   * - ``FLUCTARA_PORT``
     - ``8000``
     - Server bind port.
   * - ``FLUCTARA_AUTH_SECRET``
     - ephemeral dev secret
     - Required in production so access, refresh, and MFA challenge tokens
       survive restarts.

Database Configuration
-----------------------

**In-memory auxiliary stores (default):** with no ``FLUCTARA_DB_PATH`` set,
auth-related auxiliary stores use ``:memory:`` for local test isolation.
Production must set explicit file paths.

**SQLite (development):**

.. code-block:: bash

   export FLUCTARA_DB_PATH="./fluctara.db"

**SQLite (production):**

.. code-block:: bash

   export FLUCTARA_DB_PATH="/var/lib/fluctara/app.db"
   export FLUCTARA_DB_URL="sqlite:////var/lib/fluctara/app.db"
   export FLUCTARA_AUTH_DB_PATH="/var/lib/fluctara/auth.db"
   export FLUCTARA_BILLING_DB_PATH="/var/lib/fluctara/billing.db"
   export FLUCTARA_MAIL_DB_PATH="/var/lib/fluctara/mail.db"
   export FLUCTARA_PRODUCTION="true"
   export FLUCTARA_MAIL_TRANSPORT="sink"
   export FLUCTARA_MAIL_ALLOW_REAL_SEND="false"
   export FLUCTARA_IMAP_ALLOW_REAL_POLL="false"
   export FLUCTARA_MAIL_READINESS_REPORT_PATH="/var/backups/fluctara/evidence/mail-readiness.json"

Auth state follows ``FLUCTARA_AUTH_DB_PATH``. When ``FLUCTARA_PRODUCTION=true``,
``FLUCTARA_AUTH_DB_PATH``, ``FLUCTARA_BILLING_DB_PATH``, and
``FLUCTARA_MAIL_DB_PATH`` must all be explicit; the service refuses implicit
sibling database paths.

Billing state follows ``FLUCTARA_BILLING_DB_PATH`` when it is set. When it is
not set, checkout sessions, local subscriptions, invoices, granted-access
entitlements, and webhook ledgers fall back to ``billing.db`` beside
``FLUCTARA_DB_PATH``. With no application DB path configured, auxiliary stores
use ``:memory:`` for local test isolation only.

After setting the application database path, run migrations explicitly:

.. code-block:: bash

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
