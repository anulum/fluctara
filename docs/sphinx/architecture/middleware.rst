Middleware Stack
================

Fluctara's middleware pipeline processes every HTTP request. The stack
is defined in ``src/fluctara/server.py`` and the implementations live
in ``src/fluctara/middleware/``.

Starlette processes middleware bottom-to-top (last added = outermost),
so the registration order in ``create_app()`` determines execution
order.

Execution Order
----------------

.. list-table::
   :header-rows: 1
   :widths: 5 25 70

   * - #
     - Middleware
     - Purpose
   * - 1
     - ``RequestIDMiddleware``
     - Injects ``X-Request-ID`` header (UUID) into every request for
       traceability across logs and responses.
   * - 2
     - ``AccessLogMiddleware``
     - Logs method, path, status code, and response time for every
       request.
   * - 3
     - ``CORSMiddleware``
     - Handles Cross-Origin Resource Sharing. Configurable origins
       (passed to ``create_app(cors_origins=...)``), allows credentials,
       all methods, all headers.
   * - 4
     - ``RateLimiterMiddleware``
     - Token-bucket rate limiting. Default: 30 requests per 60 seconds
       on paths matching ``/api/v1/audio/`` (the most compute-intensive
       endpoints). Returns ``429 Too Many Requests`` when exceeded.
   * - 5
     - ``InputValidatorMiddleware``
     - Validates request body size. Default limit: 1 MB. Returns
       ``413 Payload Too Large`` for oversized bodies. Prevents memory
       exhaustion from malicious payloads.
       JSON and form bodies are also refused with ``400`` for a ``<script``
       tag, an ``on…=`` event handler, or SQL injection structure
       (``UNION SELECT``, a stacked statement after ``;``, a quote followed
       by an ``OR``/``AND`` tautology or a ``--``/``/*`` comment,
       ``DROP``/``ALTER``/``TRUNCATE TABLE``); text that only contains SQL
       words passes. Queries are parameterised; the scan is defence in depth.
   * - 6
     - ``SecurityHeadersMiddleware``
     - Sets security response headers on every response:

       - ``Strict-Transport-Security`` (HSTS enabled)
       - ``X-Frame-Options: DENY``
       - ``X-Content-Type-Options: nosniff``
       - ``Content-Security-Policy`` (restrictive default)
       - ``Referrer-Policy: strict-origin-when-cross-origin``
       - ``Permissions-Policy`` (camera, microphone, geolocation denied)

Configuration
--------------

Middleware parameters are configured via ``create_app()`` arguments or
environment variables:

.. code-block:: python

   app = create_app(
       cors_origins=["https://fluctara.com", "http://localhost:5173"]
   )

Rate limiter, body size, and security header policies are currently
hardcoded with sensible defaults. Future configuration will be exposed
through ``src/fluctura/config.py``.
