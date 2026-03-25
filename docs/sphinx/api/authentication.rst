Authentication & User Management
==================================

**Module:** ``src/fluctara/api/v1/auth.py``
**Prefix:** ``/api/v1/auth``

Endpoints
---------

.. list-table::
   :header-rows: 1
   :widths: 10 30 20 40

   * - Method
     - Path
     - Request Model
     - Description
   * - POST
     - ``/register``
     - ``RegisterRequest``
     - Create a new user account. Accepts email, display name, and
       password. Returns user object with generated UUID.
   * - POST
     - ``/login``
     - ``LoginRequest``
     - Authenticate with email and password. Returns JWT access token
       and refresh token.
   * - GET
     - ``/me``
     - —
     - Retrieve the authenticated user's profile. Requires
       ``Authorization: Bearer <token>`` header.
   * - PATCH
     - ``/preferences``
     - ``PreferencesRequest``
     - Update user preferences (notification settings, default
       protocol, preferred carrier frequency, etc.).

Request Models
--------------

**RegisterRequest:**

.. code-block:: json

   {
     "email": "user@example.com",
     "display_name": "Alice",
     "password": "secure_password"
   }

**LoginRequest:**

.. code-block:: json

   {
     "email": "user@example.com",
     "password": "secure_password"
   }

**PreferencesRequest:**

.. code-block:: json

   {
     "default_protocol": "gamma",
     "carrier_hz": 400,
     "notification_email": true,
     "notification_push": false
   }
