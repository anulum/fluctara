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
       password. Queues account verification mail and returns
       ``verification_required`` without issuing an application session.
   * - POST
     - ``/login``
     - ``LoginRequest``
     - Authenticate a verified account with email and password. Returns
       JWT access token and refresh token, or ``email_verification_required``
       when the password is correct but the account email is unverified.
   * - POST
     - ``/email/verify``
     - ``EmailVerificationRequest``
     - Consume a registration verification token and mark the account
       email as verified.
   * - POST
     - ``/email/resend-verification``
     - ``ResendEmailVerificationRequest``
     - Request another verification email if the account exists and still
       needs verification. The response is intentionally non-enumerating.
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

**EmailVerificationRequest:**

.. code-block:: json

   {
     "email": "user@example.com",
     "token": "verification-token-from-email"
   }

**ResendEmailVerificationRequest:**

.. code-block:: json

   {
     "email": "user@example.com"
   }

**PreferencesRequest:**

.. code-block:: json

   {
     "default_protocol": "gamma",
     "carrier_hz": 400,
     "notification_email": true,
     "notification_push": false
   }
