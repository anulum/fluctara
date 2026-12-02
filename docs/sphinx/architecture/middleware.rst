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

Validation-Error Responses
--------------------------

``fluctara.middleware.validation_errors`` pairs
``JsonUnicodeBoundaryMiddleware`` (the innermost ASGI JSON boundary
refusing unpaired UTF-16 surrogates before routing, bounded to
``MAX_BODY_BYTES``) with the ``RequestValidationError`` handler
``validation_error_response``.

``validation_error_response`` and ``json_safe`` encode validation error
details iteratively (no Python recursion) under explicit bounds so
deeply nested or oversized client payloads never turn a ``422`` into a
``500``:

- Nested containers beyond ``MAX_ECHO_DEPTH`` (``16``) are replaced
  with ``MAX_DEPTH_MARKER`` (``"<truncated: maximum depth exceeded>"``).
- Echoed error fields exceeding ``MAX_ECHO_NODES`` (``512``) containers
  and items are replaced with ``MAX_NODES_MARKER``
  (``"<truncated: maximum size exceeded>"``), while ``loc`` path lists
  remain intact.
- Circular references become ``CYCLE_MARKER``
  (``"<circular reference>"``); shared non-cyclic siblings are
  preserved.
- Non-finite floats (``NaN``, ``Infinity``, ``-Infinity``) become
  strings, lone UTF-16 surrogates in strings and keys become
  ``U+FFFD``, and raw byte buffers decode as UTF-8 with ``U+FFFD``
  replacement.

These bounds apply to bodies the interpreter's ``json`` decoder takes. It
refuses deeper nesting: beyond about 990 levels on Python 3.11, which counts
each level against the recursion limit, and about 10000 on 3.12 and later,
which production runs. FastAPI's body parser answers such a body with a fixed
``400`` (``{"detail": "There was an error parsing the body"}``) before
validation, so it never reaches the ``422`` handler and never becomes a
``500``.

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

Response Caching Middleware
---------------------------

``ResponseCacheMiddleware`` (``src/fluctara/middleware/response_cache.py``) is
mounted in ``create_app()`` on ``/api/v1/`` as a pure-ASGI middleware that adds
``ETag`` (truncated SHA-256) and default ``Cache-Control`` headers and handles
conditional ``304 Not Modified`` requests for small known-length ``GET`` ``200``
responses up to ``max_cache_bytes`` (default ``1 MiB``). Unknown-length chunked
streams of any media type (responses without ``Content-Length``),
streaming/archive media types (``audio/*``, ``video/*``, ``text/event-stream``,
``application/octet-stream``, ``application/zip``), ``Content-Disposition:
attachment`` downloads, responses with ``Content-Length > max_cache_bytes``, and
responses carrying ``Cache-Control: no-store`` or an upstream ``ETag`` bypass
buffering immediately and stream directly to the client with strictly bounded
memory. Existing upstream ``Cache-Control`` headers and multi-value response
headers (such as multiple ``Set-Cookie`` entries) are preserved intact.
