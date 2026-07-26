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
       when the password is correct but the account email is unverified. A
       successful session issuance queues a mandatory login-alert security
       notice.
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
   * - POST
     - ``/password-reset/request``
     - ``PasswordResetRequest``
     - Request a password reset email if the account exists and is verified.
       The response is intentionally non-enumerating.
   * - POST
     - ``/password-reset/confirm``
     - ``PasswordResetConfirmRequest``
     - Consume a single-use password reset token, update the password, revoke
       stored refresh sessions, queue a password-changed security notice, and
       clear browser session cookies.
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
   * - POST
     - ``/mfa/enroll``
     - —
     - Begin TOTP enrollment for the authenticated account.
   * - POST
     - ``/mfa/enable``
     - ``MFACodeRequest``
     - Confirm TOTP enrollment, return one-time recovery codes, and queue a
       mandatory MFA-enabled security notice.
   * - POST
     - ``/mfa/verify``
     - ``MFACodeRequest``
     - Complete the second login step with a TOTP or recovery code and issue
       the normal browser/API session. The password-only MFA challenge does
       not queue a login alert; this final session issuance does.
   * - POST
     - ``/mfa/disable``
     - ``MFACodeRequest``
     - Disable TOTP after proving current-code possession and queue a
       mandatory MFA-disabled security notice.
   * - GET
     - ``/audit/events``
     - Query parameters
     - Query the newest verified authentication security events. The caller
       must hold the operator role configured by ``FLUCTARA_OPERATOR_USERS``.
       Supports ``user_id``, ``event_type``, ``before_sequence``, and bounded
       ``limit`` filters.

Authentication Audit Trail
--------------------------

Login outcomes, first-seen client fingerprints, MFA lifecycle events, and
password-reset events are appended to ``FLUCTARA_AUTH_DB_PATH``. Each record
authenticates the preceding record with a domain-separated HMAC-SHA256 chain,
so mutation, insertion, reordering, and deletion within the chain are detected
by the operator query. If the chain is invalid, the endpoint returns no events
and identifies the first invalid sequence. Detecting truncation of the newest
records requires the operator to checkpoint the latest ``event_mac`` outside
the auth database; the query response exposes ``head_sequence`` and the
non-secret ``head_event_mac`` for this purpose.

Raw email addresses, client addresses, and user-agent values are never stored
in the audit table. The store retains only keyed pseudonymous fingerprints for
account and client-context correlation. A new fingerprint is a source-address
plus user-agent heuristic, not hardware device attestation. Passwords, MFA
codes, recovery codes, cookies, bearer tokens, and other credentials are
rejected from event metadata.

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

**PasswordResetRequest:**

.. code-block:: json

   {
     "email": "user@example.com"
   }

**PasswordResetConfirmRequest:**

.. code-block:: json

   {
     "email": "user@example.com",
     "token": "password-reset-token-from-email",
     "password": "new_secure_password"
   }

**PreferencesRequest:**

.. code-block:: json

   {
     "default_protocol": "gamma",
     "carrier_hz": 400,
     "notification_email": true,
     "notification_push": false
   }

**MFACodeRequest:**

.. code-block:: json

   {
     "code": "123456"
   }
