# Authentication & User Management

**Modules:** `src/fluctara/api/v1/auth.py`, `src/fluctara/api/v1/auth_passkeys.py`, and `src/fluctara/api/v1/auth_email_change.py` **Prefix:** `/api/v1/auth`

## Endpoints

| Method | Path                               | Request Model                         | Description                                                                                                                                                                                                                                                                            |
|--------|------------------------------------|---------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/register`                        | `RegisterRequest`                     | Create a new user account. Accepts email, display name, and password. Queues account verification mail and returns `verification_required` without issuing an application session.                                                                                                     |
| POST   | `/login`                           | `LoginRequest`                        | Authenticate a verified account with email and password. Returns JWT access token and refresh token, or `email_verification_required` when the password is correct but the account email is unverified. A successful session issuance queues a mandatory login-alert security notice.  |
| POST   | `/email/verify`                    | `EmailVerificationRequest`            | Consume a registration verification token and mark the account email as verified.                                                                                                                                                                                                      |
| POST   | `/email/resend-verification`       | `ResendEmailVerificationRequest`      | Request another verification email if the account exists and still needs verification. The response is intentionally non-enumerating.                                                                                                                                                  |
| POST   | `/email/change/request`            | `EmailChangeRequest`                  | With a current session and fresh password, queue an old-address security notice and a 30-minute proof for the proposed new address. The response does not disclose address occupancy.                                                                                                    |
| POST   | `/email/change/confirm`            | `EmailChangeConfirmation`             | Consume the new-address proof from the requesting account's current session. Atomically change the verified address, revoke refresh sessions, invalidate earlier access/WebSocket sessions and passkey ceremonies, and hold grant and operator authority separately.                       |
| POST   | `/email/change/approve-role`       | `EmailChangeApproval`                 | A different active operator approves the new identity for the operator-authority hold. Only configured operator IDs regain the role.                                                                                                                                                |
| POST   | `/email/change/approve-grant`      | `EmailChangeApproval`                 | A different active operator approves the product-grant hold. An old direct grant moves to the verified address only after its configuration source is retired; ordinary accounts receive approval without inventing a grant.                                                          |
| POST   | `/email/change/approve-grant-revoke` | `EmailChangeApproval`                 | A different active operator retires the old-address grant and releases the product hold without transferring rights. The old configuration source must be removed and the new address must have no grant. |
| POST   | `/password-reset/request`          | `PasswordResetRequest`                | Request a password reset email if the account exists and is verified. The response is intentionally non-enumerating.                                                                                                                                                                   |
| POST   | `/password-reset/confirm`          | `PasswordResetConfirmRequest`         | Consume a single-use password reset token, update the password, revoke stored refresh sessions, atomically rotate the account session epoch (invalidating active access tokens and pending MFA challenges) and the passkey-registration security epoch (invalidating pending registration ceremonies), queue a password-changed security notice, and clear browser session cookies. |
| GET    | `/me`                              | —                                     | Retrieve the authenticated user's profile. Requires a current session (Bearer header or access cookie).                                                                                                                                                                                |
| PATCH  | `/preferences`                     | `PreferencesRequest`                  | Merge user preferences (notification settings, default protocol, preferred carrier frequency, etc.). `time_zone` is the account's IANA time zone (for example `Europe/Zurich`), which ARSIS uses for local time; a name that is not an IANA zone, or the host-dependent `localtime` and the `Factory` placeholder, returns 422.                                                                                                                                                                                  |
| POST   | `/mfa/enroll`                      | `MFAEnrollRequest`                    | Begin TOTP enrolment after fresh password reauthentication. Returns `409` if MFA is already active.                                                                                                                                                                                   |
| POST   | `/mfa/enable`                      | `MFACodeRequest`                      | Confirm TOTP enrolment, rotate the account security epoch, return 80-bit recovery codes and rotated session credentials, and queue a post-commit MFA-enabled notice.                                                                                                                 |
| POST   | `/mfa/verify`                      | `MFACodeRequest`                      | Complete the second login step with a TOTP or recovery code and issue the normal browser/API session. The password-only MFA challenge does not queue a login alert; this final session issuance does.                                                                                  |
| POST   | `/mfa/disable`                     | `MFACodeRequest`                      | Disable TOTP after proving current-code possession, rotate the account security epoch, and queue a post-commit MFA-disabled security notice.                                                                                                                                           |
| GET    | `/passkeys`                            | —                                     | List the authenticated account's credential IDs, labels, authenticator properties, transports, AAGUID, attestation verification state, and timestamps. Public keys are not returned.                                                                                                     |
| POST   | `/passkeys/signup/options`             | `PasskeySignupOptionsRequest`         | Begin passwordless account signup with a resident, user-verified passkey (no password required). Requests direct attestation when tenant FIDO2 MDS3 policy applies.                                                                                                                    |
| POST   | `/passkeys/signup/verify`              | `PasskeySignupVerifyRequest`          | Verify the signup attestation against the RP origin allow-list and optional MDS3 policy, create the passwordless account (`has_password: false`), persist the passkey, and queue registration email verification.                                                                      |
| POST   | `/passkeys/reauthentication/options`   | —                                     | Begin fresh passkey possession proof for an authenticated account so passwordless or passkey-equipped accounts can enrol a backup passkey without a password.                                                                                                                           |
| POST   | `/passkeys/registration/options`       | `PasskeyRegistrationOptionsRequest`   | Begin resident-passkey registration after access-token authentication plus fresh password proof or fresh passkey reauthentication proof.                                                                                                                                               |
| POST   | `/passkeys/registration/verify`        | `PasskeyRegistrationVerifyRequest`    | Consume the one-use ceremony and verify the browser attestation against the configured RP ID, origin allow-list, challenge, presence, user verification, and optional FIDO2 MDS3 policy before storing the public credential.                                                          |
| POST   | `/passkeys/authentication/options`     | `PasskeyAuthenticationOptionsRequest` | Begin discoverable/conditional-mediation sign-in (with no email required), email-hinted passwordless sign-in, or continuation of the password-step challenge cookie. Enforces per-account lockout and remains non-enumerating.                                                         |
| POST   | `/passkeys/authentication/verify`      | `PasskeyAuthenticationVerifyRequest`  | Verify the authenticator signature, RP ID, origin allow-list, challenge, user verification, credential ownership (and user handle when present), lockout state, and signature counter before issuing the normal session.                                                                |
| POST   | `/passkeys/recovery/request`           | `PasskeyRecoveryRequest`              | Queue a single-use verified-email passkey recovery link without revealing account existence.                                                                                                                                                                                           |
| POST   | `/passkeys/recovery/options`           | `PasskeyRecoveryOptionsRequest`       | Validate a verified-email passkey recovery proof and issue a replacement resident-passkey registration ceremony bound to the account's passkey security epoch.                                                                                                                         |
| POST   | `/passkeys/recovery/verify`            | `PasskeyRecoveryVerifyRequest`        | Verify the replacement passkey attestation, consume the recovery proof once, atomically rotate account session and passkey epochs, revoke refresh sessions, queue a mandatory security alert, and persist the replacement credential.                                                    |
| DELETE | `/passkeys/{credential_id}`            | `PasskeyDeleteRequest`                | Delete one credential owned by the authenticated account after fresh password or passkey reauthentication, rotating the security epoch and queuing a passkey-removed security notice; refuses with `409` if deleting the last remaining passkey on a passwordless account. |
| GET    | `/audit/events`                    | Query parameters                      | Query the newest verified authentication security events. The caller must hold the operator role configured by `FLUCTARA_OPERATOR_USERS`. Supports `user_id`, `event_type`, `before_sequence`, and bounded `limit` filters.                                                            |

## One-Time Codes

A TOTP code is accepted for the current 30-second step or one step either side, and only once: `/mfa/enable`,
`/mfa/verify` and `/mfa/disable` record the step of each accepted code and refuse that step or any earlier one for
the account (RFC 6238, section 5.2). A code that already enabled MFA or completed a login cannot complete another
login; the next code can. Recovery codes carry 80 bits of Crockford Base32
entropy (`XXXX-XXXX-XXXX-XXXX`), are stored as keyed HMAC-SHA256 digests,
and are consumed atomically inside `BEGIN IMMEDIATE` transactions. Each
`fl_mfa` login challenge carries a unique `jti` recorded on completion so
a captured challenge cookie cannot be replayed. Calling `/logout-all`,
`/mfa/enable`, `/mfa/disable`, or `DELETE /passkeys/{credential_id}`
advances the account security epoch, immediately rejecting prior access
tokens and closing open WebSockets (expired WebSocket tokens close with
code `4401`).

## Limits on Guessing

Five wrong passwords in a row lock the sign-in of an account for 15 minutes. Each further lock lasts twice as long, up to 24 hours, and a successful sign-in clears the count. A signed-in account that proves its password before a sensitive change (a new email address, a passkey, the second factor) has a count of its own under the same rules. Somebody who locks the sign-in from outside therefore cannot keep the owner from protecting the account. The codes of the second factor are counted for each action. A locked request answers `429` with `Retry-After`.

## Verified Account Email Change

The account holder starts the change from the app's Security page, proves the current password, and confirms the link sent to the new inbox while signed in to the same account. The old inbox receives a token-free security notice. The proof is stored only as a hash, expires after 30 minutes, and is consumed once. The old address remains reserved after confirmation so another registration cannot inherit rights from stale external configuration.

Confirmation rotates the account security epoch, closes existing browser sessions, revokes refresh tokens and passkey registration ceremonies, and rejects stale bearer tokens and WebSocket connections. Both authority holds remain durable until a **different active operator** approves each one separately; self-approval is refused. An account without a configured operator role or direct grant can still clear both holds without acquiring those rights.

An operator must verify the new identity outside this API before either approval. For a direct grant, remove the old address from `FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS` and `FLUCTARA_BILLING_GRANTED_ACCESS` before calling `approve-grant` to transfer or `approve-grant-revoke` to retire it. Removing a configuration source does not itself transfer or revoke the persisted grant. The billing database records a source-address retirement or revocation tombstone, preventing stale configuration from re-seeding it after restart. A pre-existing grant at the new address blocks release of the hold until independently resolved; it cannot be acquired incidentally by changing email. Do not edit account emails or suspension flags directly in SQL: that bypasses proof, revocation, reservation, and approval records. If no distinct active operator is available, the holds stay in place until one is activated through the separate governed operator-identity process.

All five change endpoints require a current access session. Cookie-authenticated requests also require the `X-CSRF-Token` header matching the `fl_csrf` cookie. The approval requests use `{"target_user_id":"..."}`; the account identifier must be obtained through an authorised operator workflow, not inferred from an email address.

## Sessions After Account Erasure

Every access token carries the account's security epoch, and each request and socket compares it with the account's
current epoch. An id without an account row reads as epoch 0, the epoch every new account starts with. Account
erasure (`DELETE /api/v1/privacy/data`) therefore also writes a tombstone in the auth database holding only the opaque
account id and the erasure time; an erased id reads as epoch −1, which no token carries, so its access tokens and
other epoch-bound credentials stop at erasure — HTTP requests answer 401 and sockets are refused at the handshake —
instead of running out their remaining lifetime (15 minutes for an access token). The tombstone also keeps the epoch
the account had at erasure, for one exception: a token that was current at erasure may repeat `DELETE
/api/v1/privacy/data`. With the same idempotency key this replays the receipt, and it finishes a job that a failing
later component left partial (the auth store is erased early in the job). Tombstones are pruned after 30 days, the
lifetime of the longest session credential.

## Authentication Audit Trail

Login outcomes, first-seen client fingerprints, MFA lifecycle events, and password-reset events are appended to `FLUCTARA_AUTH_DB_PATH`. Each record authenticates its positive contiguous SQLite sequence, event fields, and the preceding record with a domain-separated HMAC-SHA256 chain, so mutation, insertion, renumbering, reordering, and deletion within the chain are detected by the operator query. If the chain is invalid, the endpoint returns no events and identifies the first invalid sequence. Detecting truncation of the newest records requires the operator to checkpoint the latest `event_mac` outside the auth database; the query response exposes `head_sequence` and the non-secret `head_event_mac` for this purpose.

Raw email addresses, client addresses, and user-agent values are never stored in the audit table. The store retains only keyed pseudonymous fingerprints for account and client-context correlation. A new fingerprint is a source-address plus user-agent heuristic, not hardware device attestation. Passwords, MFA codes, recovery codes, cookies, bearer tokens, and other credentials are rejected from event metadata.

For password reset, session revocation and the mandatory password-change notice complete before the success event is appended, so a selective audit-write failure cannot leave an old refresh session usable. MFA enrolment, enablement, and disablement append their mandatory audit event before mutating MFA state; an audit outage therefore leaves the prior MFA state intact.

## Session Credentials on Account Routes

Routes under `/api/v1/auth/` that act for the signed-in account (`/me`, `/preferences`, `/logout-all`, `/mfa/*`, passkey listing and registration, `/audit/events`) read the `Authorization: Bearer` header first and the `fl_access` cookie only when no Bearer header is sent, the same order the API middleware uses. A cookie-authenticated `POST`, `PUT`, `PATCH` or `DELETE` must also send `X-CSRF-Token` equal to the `fl_csrf` cookie, or it is refused with `403`. `/refresh` and `/logout` read only the refresh cookie and need no CSRF header, so a browser session can always end itself.

## WebAuthn Passkeys

The server uses the maintained `webauthn` package to verify FIDO2 browser ceremonies. Registration is restricted to verified accounts with a current session plus fresh password proof; requested credentials are resident and require authenticator user verification. Authentication works both without a password and after the existing password step, making a passkey a phishing-resistant alternative to TOTP for that challenge.

Authentication options do not disclose whether the optional email exists or how many credentials it owns. Ceremony tokens are opaque, stored only as SHA-256 hashes, expire after five minutes, are purpose/account bound, and are consumed before verification. Stored state contains the credential ID, COSE public key, signature counter, transport and backup metadata, and operator label—never an authenticator private key. Signature-counter updates use a compare-and-swap write so racing non-zero-counter assertions cannot both advance the stored state. Passkey registration and authentication endpoints share the existing per-IP and process-aggregate authentication throttle.

Registration ceremonies also capture the account's revocable security epoch. Fresh password verification observes that epoch before issuing options, and the final ceremony transaction requires it to remain current. Password changes advance the epoch and delete all outstanding registration challenges in the same immediate SQLite transaction as the password-hash update. Consequently, a ceremony started with a compromised pre-reset session cannot add a credential after account recovery; an epoch-store failure rolls the password update back.

Passkey-only accounts can register without setting a password (`POST /passkeys/signup/options` and `/verify`), sign in with discoverable credentials and browser conditional mediation (`POST /passkeys/authentication/options` with an empty body), enrol backup passkeys via fresh passkey re-authentication (`POST /passkeys/reauthentication/options`), and recover access through a verified-email link (`POST /passkeys/recovery/request`, `/options`, `/verify`) that rotates both session and passkey security epochs atomically. Password-only accounts remain unchanged, and per-account lockouts plus IP/global authentication throttles apply across all passkey routes.

`FLUCTARA_WEBAUTHN_RP_ID` and `FLUCTARA_WEBAUTHN_ORIGIN` define the primary trust boundary and are mandatory in production. Additional HTTPS subdomains and native Android Credential Manager origins (`android:apk-key-hash:<base64url-sha256>`) may be authorised via `FLUCTARA_WEBAUTHN_ALLOWED_ORIGINS`. Clinical and research tenants can enforce offline FIDO2 MDS3 authenticator metadata attestation (without outbound runtime network fetches) via `FLUCTARA_WEBAUTHN_MDS3_POLICY_PATH`, `FLUCTARA_WEBAUTHN_MDS3_REQUIRED_TENANTS`, and `FLUCTARA_WEBAUTHN_ALLOWED_AAGUIDS`. A tenant can require MDS3 through its ORM configuration, so while `FLUCTARA_WEBAUTHN_MDS3_REQUIRED_TENANTS` names tenants, a failed tenant lookup refuses passkey registration and recovery with `503 Passkey tenant attestation policy is unavailable`.

## Request Models

**RegisterRequest:**

``` json
{
  "email": "user@example.com",
  "display_name": "Alice",
  "password": "secure_password"
}
```

**LoginRequest:**

``` json
{
  "email": "user@example.com",
  "password": "secure_password"
}
```

**EmailVerificationRequest:**

``` json
{
  "email": "user@example.com",
  "token": "verification-token-from-email"
}
```

**ResendEmailVerificationRequest:**

``` json
{
  "email": "user@example.com"
}
```

**PasswordResetRequest:**

``` json
{
  "email": "user@example.com"
}
```

**PasswordResetConfirmRequest:**

``` json
{
  "email": "user@example.com",
  "token": "password-reset-token-from-email",
  "password": "new_secure_password"
}
```

**PreferencesRequest:**

``` json
{
  "default_protocol": "gamma",
  "carrier_hz": 400,
  "notification_email": true,
  "notification_push": false
}
```

**MFACodeRequest:**

``` json
{
  "code": "123456"
}
```

Security factor mutations (``/mfa/enable``, ``/mfa/disable``, ``/mfa/recovery-codes/regenerate``, and ``DELETE /passkeys/{credential_id}``) persist their chained ``auth_audit_events`` entry and durable ``security_notice_outbox`` intent inside the same ``BEGIN IMMEDIATE`` SQLite transaction as session-epoch rotation and refresh-token revocation. ``/mfa/enable`` requires the server-issued ``enrollment_id`` and supports idempotent lost-response recovery within a short sealed handoff window.
