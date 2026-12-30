Authentication & User Management
==================================

**Modules:** ``src/fluctara/api/v1/auth.py`` and
``src/fluctara/api/v1/auth_passkeys.py`` and
``src/fluctara/api/v1/auth_email_change.py``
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
     - ``/email/change/request``
     - ``EmailChangeRequest``
     - With a current session and fresh password, queue an old-address
       notice and a 30-minute new-address proof. The response does not
       disclose address occupancy.
   * - POST
     - ``/email/change/confirm``
     - ``EmailChangeConfirmation``
     - Consume the proof from the requesting account's current session;
       change the verified address, revoke prior sessions and passkey
       ceremonies, and hold grant and operator authority separately.
   * - POST
     - ``/email/change/approve-role``
     - ``EmailChangeApproval``
     - A different active operator approves the new identity for the
       operator-authority hold. Only configured IDs regain the role.
   * - POST
     - ``/email/change/approve-grant``
     - ``EmailChangeApproval``
     - A different active operator approves the product-grant hold. An old
       direct grant moves only after its configuration source is retired;
       ordinary accounts do not acquire an invented grant.
   * - POST
     - ``/password-reset/request``
     - ``PasswordResetRequest``
     - Request a password reset email if the account exists and is verified.
       The response is intentionally non-enumerating.
   * - POST
     - ``/password-reset/confirm``
     - ``PasswordResetConfirmRequest``
     - Consume a single-use password reset token, update the password, revoke
       stored refresh sessions, atomically rotate the account session epoch
       (invalidating active access tokens and pending MFA challenges) and the
       passkey-registration security epoch (invalidating pending registration
       ceremonies), queue a password-changed security notice, and clear
       browser session cookies.
   * - GET
     - ``/me``
     - —
     - Retrieve the authenticated user's profile. Requires a current
       session (Bearer header or access cookie).
   * - PATCH
     - ``/preferences``
     - ``PreferencesRequest``
     - Merge user preferences (notification settings, default
       protocol, preferred carrier frequency, etc.). ``time_zone`` is the
       account's IANA time zone (for example ``Europe/Zurich``), which ARSIS
       uses for local time; a name that is not an IANA zone, or the
       host-dependent ``localtime`` and the ``Factory`` placeholder,
       returns 422.
   * - POST
     - ``/mfa/enroll``
     - ``MFAEnrollRequest``
     - Begin TOTP enrollment after fresh password reauthentication. Returns
       ``409`` if MFA is already active.
   * - POST
     - ``/mfa/enable``
     - ``MFACodeRequest``
     - Confirm TOTP enrollment, rotate the account security epoch, return
       80-bit Crockford Base32 recovery codes and rotated session credentials,
       and queue a post-commit MFA-enabled security notice.
   * - POST
     - ``/mfa/verify``
     - ``MFACodeRequest``
     - Complete the second login step with a TOTP or recovery code and issue
       the normal browser/API session. The password-only MFA challenge does
       not queue a login alert; this final session issuance does.
   * - POST
     - ``/mfa/disable``
     - ``MFACodeRequest``
     - Disable TOTP after proving current-code possession, rotate the account
       security epoch, and queue a post-commit MFA-disabled security notice.
   * - GET
     - ``/passkeys``
     - —
     - List the authenticated account's credential IDs, labels, authenticator
       properties, transports, AAGUID, attestation verification state, and
       timestamps. Public keys are not returned.
   * - POST
     - ``/passkeys/signup/options``
     - ``PasskeySignupOptionsRequest``
     - Begin passwordless account creation with a resident, user-verified
       passkey (no mandatory password).
   * - POST
     - ``/passkeys/signup/verify``
     - ``PasskeySignupVerifyRequest``
     - Verify the signup attestation against the RP origin allow-list and
       optional offline FIDO2 MDS3 policy, create the passwordless account,
       persist the credential, and queue email verification.
   * - POST
     - ``/passkeys/reauthentication/options``
     - —
     - Begin fresh passkey possession proof so passwordless and passkey
       accounts can enrol backup passkeys without a password.
   * - POST
     - ``/passkeys/registration/options``
     - ``PasskeyRegistrationOptionsRequest``
     - Begin registration after access-token authentication and fresh
       password or passkey reauthentication proof. Refuses with ``503`` while
       ``FLUCTARA_WEBAUTHN_MDS3_REQUIRED_TENANTS`` names tenants and the ORM
       tenant lookup fails, as do registration verify and both recovery steps.
   * - POST
     - ``/passkeys/registration/verify``
     - ``PasskeyRegistrationVerifyRequest``
     - Consume the one-use ceremony and verify the browser attestation against
       the configured RP ID, origin allow-list, challenge, presence, user
       verification, and optional MDS3 policy before storing the credential.
   * - POST
     - ``/passkeys/authentication/options``
     - ``PasskeyAuthenticationOptionsRequest``
     - Begin discoverable/conditional-mediation sign-in (no email required),
       email-hinted passwordless sign-in, or password-step continuation.
   * - POST
     - ``/passkeys/authentication/verify``
     - ``PasskeyAuthenticationVerifyRequest``
     - Verify the authenticator signature, RP ID, origin allow-list, challenge,
       user verification, ownership, lockout state, and signature counter
       before issuing the normal session.
   * - POST
     - ``/passkeys/recovery/request``
     - ``PasskeyRecoveryRequest``
     - Queue a single-use verified-email passkey recovery link without
       disclosing account existence.
   * - POST
     - ``/passkeys/recovery/options``
     - ``PasskeyRecoveryOptionsRequest``
     - Validate a verified-email recovery link and issue an epoch-bound
       replacement passkey registration ceremony.
   * - POST
     - ``/passkeys/recovery/verify``
     - ``PasskeyRecoveryVerifyRequest``
     - Consume the recovery link once, rotate session and passkey epochs,
       revoke refresh sessions, queue a mandatory security alert, and store
       the replacement passkey.
   * - DELETE
     - ``/passkeys/{credential_id}``
     - ``PasskeyDeleteRequest``
     - Delete one credential owned by the authenticated account after fresh
       password or passkey reauthentication, rotating the security epoch and
       queuing a passkey-removed security notice; refuses with ``409`` when
       removing the sole remaining passkey of a passwordless account.
   * - GET
     - ``/audit/events``
     - Query parameters
     - Query the newest verified authentication security events. The caller
       must hold the operator role configured by ``FLUCTARA_OPERATOR_USERS``.
       Supports ``user_id``, ``event_type``, ``before_sequence``, and bounded
       ``limit`` filters.

Security Epoch Rotation, Recovery Codes, and Challenge Replay Defence
---------------------------------------------------------------------

Recovery codes carry 80 bits of Crockford Base32 entropy
(``XXXX-XXXX-XXXX-XXXX``), are stored as keyed HMAC-SHA256 digests, and
are consumed atomically inside ``BEGIN IMMEDIATE`` transactions. Each
``fl_mfa`` login challenge embeds a unique ``jti`` recorded on completion so
a captured challenge cookie cannot be replayed. Calling ``/logout-all``,
``/mfa/enable``, ``/mfa/disable``, or ``DELETE /passkeys/{credential_id}``
advances the account security epoch, immediately rejecting prior access
tokens and closing open WebSockets (expired WebSocket tokens close with
code ``4401``).

Limits on Guessing
------------------

Five wrong passwords in a row lock the sign-in of an account for 15 minutes. Each
further lock lasts twice as long, up to 24 hours, and a successful sign-in clears the
count. A signed-in account that proves its password before a sensitive change (a new
email address, a passkey, the second factor) has a count of its own under the same
rules. Somebody who locks the sign-in from outside therefore cannot keep the owner from
protecting the account. The codes of the second factor are counted for each action. A
locked request answers ``429`` with ``Retry-After``.

Verified Account Email Change
-----------------------------

The account holder starts the change from the app's Security page, proves the
current password, and confirms the link sent to the new inbox while signed in
to the same account. The old inbox receives a token-free security notice. The
proof is stored only as a hash, expires after 30 minutes, and is consumed
once. The old address stays reserved after confirmation, so another
registration cannot inherit rights from stale external configuration.

Confirmation rotates the account security epoch, closes existing browser
sessions, revokes refresh tokens and passkey registration ceremonies, and
rejects stale bearer tokens and WebSocket connections. Both durable authority
holds require separate approval by a different active operator; self-approval
is refused. Accounts without an operator role or direct grant can clear both
holds without acquiring those rights.

An operator must verify the new identity outside this API before approval.
For a direct grant, first remove the old address from
``FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS`` and
``FLUCTARA_BILLING_GRANTED_ACCESS``. The billing database records a
source-address retirement when the grant moves, preventing stale
configuration from re-seeding it after restart. Never edit account emails or
suspension flags directly in SQL. If no distinct active operator is
available, the holds stay in place until one is activated through the
separate governed operator-identity process.

All four change endpoints require a current access session.
Cookie-authenticated requests also require ``X-CSRF-Token`` matching the
``fl_csrf`` cookie. Approval requests use ``target_user_id`` from an
authorised operator workflow, not an email-address guess.

Authentication Audit Trail
--------------------------

Login outcomes, first-seen client fingerprints, MFA lifecycle events, and
password-reset events are appended to ``FLUCTARA_AUTH_DB_PATH``. Each record
authenticates its positive contiguous SQLite sequence, event fields, and the
preceding record with a domain-separated HMAC-SHA256 chain, so mutation,
insertion, renumbering, reordering, and deletion within the chain are detected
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

For password reset, session revocation and the mandatory password-change notice
complete before the success event is appended, so a selective audit-write
failure cannot leave an old refresh session usable. MFA enrollment, enablement,
and disablement append their mandatory audit event before mutating MFA state;
an audit outage therefore leaves the prior MFA state intact.

Sessions After Account Erasure
------------------------------

Every access token carries the account's security epoch, and each request and
socket compares it with the account's current epoch. An id without an account
row reads as epoch 0, the epoch every new account starts with. Account erasure
(``DELETE /api/v1/privacy/data``) therefore also writes a tombstone in the auth
database holding only the opaque account id and the erasure time; an erased id
reads as epoch −1, which no token carries, so its access tokens and other
epoch-bound credentials stop at erasure — HTTP requests answer 401 and sockets
are refused at the handshake — instead of running out their remaining lifetime
(15 minutes for an access token). The tombstone also keeps the epoch the
account had at erasure, for one exception: a token that was current at erasure
may repeat ``DELETE /api/v1/privacy/data``. With the same idempotency key this
replays the receipt, and it finishes a job that a failing later component left
partial (the auth store is erased early in the job). Tombstones are pruned after
30 days, the lifetime of the longest session credential.

Session Credentials on Account Routes
-------------------------------------

Routes under ``/api/v1/auth/`` that act for the signed-in account (``/me``,
``/preferences``, ``/logout-all``, ``/mfa/*``, passkey listing and
registration, ``/audit/events``) read the ``Authorization: Bearer`` header
first and the ``fl_access`` cookie only when no Bearer header is sent, the same
order the API middleware uses. A cookie-authenticated ``POST``, ``PUT``,
``PATCH`` or ``DELETE`` must also send ``X-CSRF-Token`` equal to the
``fl_csrf`` cookie, or it is refused with ``403``. ``/refresh`` and
``/logout`` read only the refresh cookie and need no CSRF header, so a browser
session can always end itself.

WebAuthn Passkeys
-----------------

The server uses the maintained ``webauthn`` package to verify FIDO2 browser
ceremonies. Registration is restricted to verified accounts with a current
session plus fresh password proof; requested credentials are resident and
require authenticator user verification. Authentication works both without a
password and after the existing password step, making a passkey a
phishing-resistant alternative to TOTP for that challenge.

Authentication options do not disclose whether the optional email exists or
how many credentials it owns. Ceremony tokens are opaque, stored only as
SHA-256 hashes, expire after five minutes, are purpose/account bound, and are
consumed before verification. Stored state contains the credential ID, COSE
public key, signature counter, transport and backup metadata, and operator
label—never an authenticator private key. Signature-counter updates use a
compare-and-swap write so racing non-zero-counter assertions cannot both
advance the stored state. Passkey registration and authentication endpoints
share the existing per-IP and process-aggregate authentication throttle.

Registration ceremonies also capture the account's revocable security epoch.
Fresh password verification observes that epoch before issuing options, and
the final ceremony transaction requires it to remain current. Password changes
advance the epoch and delete all outstanding registration challenges in the
same immediate SQLite transaction as the password-hash update. Consequently, a
ceremony started with a compromised pre-reset session cannot add a credential
after account recovery; an epoch-store failure rolls the password update back.

``FLUCTARA_WEBAUTHN_RP_ID`` and ``FLUCTARA_WEBAUTHN_ORIGIN`` define the trust
boundary and are mandatory in production. Outside local development the origin
must use HTTPS, and its host must equal or be a subdomain of the RP ID. This
server slice supplies the browser-ready JSON ceremony API; interactive portal
controls still need a separate browser-UX lane.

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


Security factor mutations (``/mfa/enable``, ``/mfa/disable``, ``/mfa/recovery-codes/regenerate``, and ``DELETE /passkeys/{credential_id}``) persist their chained ``auth_audit_events`` entry and durable ``security_notice_outbox`` intent inside the same ``BEGIN IMMEDIATE`` SQLite transaction as session-epoch rotation and refresh-token revocation. ``/mfa/enable`` requires the server-issued ``enrollment_id`` and supports idempotent lost-response recovery within a short sealed handoff window.
