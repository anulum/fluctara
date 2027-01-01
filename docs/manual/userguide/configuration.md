<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Configuration guide
-->

# Configuration

Fluctara uses a minimal configuration approach with sensible defaults. Most settings are configured at server startup or via API endpoints at runtime.

## Environment Variables

| Variable                             | Default                                                   | Description                                                                                                                                                                                                                    |
|--------------------------------------|-----------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `FLUCTARA_DB_PATH`                   | `fluctara.db`                                             | Primary application SQLite database path. In production this should point outside the code tree, normally `/var/lib/fluctara/app.db`.                                                                                          |
| `FLUCTARA_DB_POOL_SIZE`              | `20`                                                      | Persistent SQLAlchemy connection pool size for file-backed SQLite and PostgreSQL engines (integer `>= 1`). |
| `FLUCTARA_DB_MAX_OVERFLOW`           | `25`                                                      | Maximum overflow connections above `FLUCTARA_DB_POOL_SIZE` (integer `>= 0`; default `20 + 25 = 45 >= 40` anyio worker threads). |
| `FLUCTARA_DB_POOL_TIMEOUT_S`         | `10.0`                                                    | Seconds a pooled SQLAlchemy checkout waits before failing fast (positive finite number). |
| `FLUCTARA_AUTH_DB_PATH`              | `auth.db` beside `FLUCTARA_DB_PATH`                       | Auth and account-security SQLite database path. Users, password hashes, MFA state, WebAuthn public credentials and one-use challenges, refresh tokens, login guard rows, and tamper-evident auth audit events are stored here. |
| `FLUCTARA_BILLING_DB_PATH`           | `billing.db` beside `FLUCTARA_DB_PATH`                    | Dedicated billing SQLite database path for subscriptions, checkout sessions, invoices, granted-access entitlements, webhook ledgers, and audio render operations, queued requests and retained results.                                                                                       |
| `FLUCTARA_AUDIO_RENDER_WORKERS`      | `1`                                                       | Simultaneous native audio renders per server process, 1–8. Not a memory or CPU limit; see the audio render capacity runbook.                                                                                                   |
| `FLUCTARA_AUDIO_RENDER_WAIT_SECONDS` | `20`                                                      | Seconds a render request waits for completion before answering 202 with its queue state, 0–25.                                                                                                                                |
| `FLUCTARA_AUDIO_RENDER_SHUTDOWN_SECONDS` | `30`                                                  | Seconds shutdown waits for running renders, 0–3600.                                                                                                                                                                            |
| `FLUCTARA_RESOURCE_STORAGE_BYTES`    | `1073741824`                                              | Shared budget for retained encrypted audio results in the billing database. Results are never deleted automatically.                                                                                                          |
| `FLUCTARA_RIGHTS_DB_PATH`            | `rights.db` beside `FLUCTARA_DB_PATH`                     | CTX-RIGHTS jobs, component state, consent decisions, restrictions, legal-hold instructions, rectification evidence, and backup tombstones.                                                                                     |
| `FLUCTARA_DELIVERY_DB_PATH`          | `delivery.db` beside `FLUCTARA_DB_PATH`                   | Owner-scoped append-only delivery receipts, synchronisation evidence and authenticated chain-head checkpoints.                                                                                                                 |
| `FLUCTARA_EVIDENCE_GRAPH_DB_PATH`    | `evidence-graph.db` beside `FLUCTARA_DB_PATH`             | Pseudonymous immutable intervention graph revisions, corrections, exports, subject mappings and authenticated chain heads.                                                                                                     |
| `FLUCTARA_SKYFIELD_EPHEMERIS`        | unset                                                     | Path to a JPL SPK planetary ephemeris (for example DE440s). When the file exists, chart and realtime positions come from it through Skyfield; see [COSMIC Ephemeris](../api/cosmic-ephemeris.md).                          |
| `FLUCTARA_SKYFIELD_EPHEMERIS_SHA256` | unset                                                     | SHA-256 that the file has to have. With another digest it does not serve, and the approximate model answers.                                                                                                                   |
| `FLUCTARA_SKYFIELD_CACHE`            | `~/.cgp_ephemeris`                                        | Directory searched for `de421.bsp` when `FLUCTARA_SKYFIELD_EPHEMERIS` is unset.                                                                                                                                                |
| `FLUCTARA_STREAM_CACHE_DIR`          | `fluctara_stream_cache` in the temporary directory        | Directory of the rendered WAV files that `GET /api/v1/stream/audio` serves. |
| `FLUCTARA_STREAM_CACHE_MAX_BYTES`    | `8589934592` (8 GiB)                                      | Size of these files together. The ones that nobody asked for longest make room; when all are in use, a new stream answers `503`. |
| `FLUCTARA_ENABLE_SKYFIELD_DOWNLOAD`  | unset                                                     | `1` lets the first position request download `de421.bsp` (16.8 MB) from JPL into the configured location. Leave unset in production and provision the file at deploy time.                                                    |
| `FLUCTARA_GENERATIVE_MODEL_PATH`     | unset                                                     | Path to the server-selected ONNX soundscape model for `/api/v1/audio/generative`. When unset, generative requests answer `503`.                                                                                                |
| `FLUCTARA_GENERATIVE_MODEL_SHA256`   | unset                                                     | 64-character hexadecimal SHA-256 digest that `FLUCTARA_GENERATIVE_MODEL_PATH` must match before ONNX Runtime loads it. Missing or mismatched digests log an error and answer `503`.                                            |
| `FLUCTARA_ARCANE_MODEL`              | unset                                                     | Path to the optional local ONNX model for the coaching facade. When unset, the coach answers with deterministic templates.                                                                                                     |
| `FLUCTARA_ARCANE_MODEL_SHA256`       | unset                                                     | 64-character hexadecimal SHA-256 digest that `FLUCTARA_ARCANE_MODEL` must match before ONNX Runtime loads it. Missing or mismatched digests log an error and keep template replies.                                            |
| `FLUCTARA_CORS_ORIGINS`              | Fluctara production origins                               | Comma-separated list of allowed CORS origins. Authenticated WebSocket handshakes from a browser must come from one of them.                                                                                                     |
| `FLUCTARA_APP_BASE_URL`             | `https://app.fluctara.com`                                | App origin used in account emails and the only origin accepted for subscription checkout return URLs. |
| `FLUCTARA_HOST`                      | `0.0.0.0`                                                 | Server bind address.                                                                                                                                                                                                           |
| `FLUCTARA_PORT`                      | `8000`                                                    | Server bind port.                                                                                                                                                                                                              |
| `FLUCTARA_AUTH_SECRET`               | ephemeral dev secret                                      | Required in production for MFA-secret encryption and verification of legacy HMAC auth tokens during the migration window.                                                                                                      |
| `FLUCTARA_AUTH_SECRET_PREVIOUS`      | unset                                                     | Comma-separated earlier auth secrets, newest first, kept only while rotating `FLUCTARA_AUTH_SECRET`. A stored TOTP secret sealed under one of them is re-sealed under the current secret when read, and every row is re-sealed when the process MFA store starts; then remove it. Without it a rotation leaves MFA accounts with their recovery codes only. |
| `FLUCTARA_PRIVACY_HMAC_KEY`          | development fallback only                                 | Key for non-reversible subject references in privacy evidence, for pseudonymised records (`/api/v1/privacy/anonymize`) and for research exports. Production requires an explicit value of at least 32 bytes, separate from auth keys: server start-up refuses without it, and so does any other process that pseudonymises (since 2026-11-25).                                                                            |
| `FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY` | unset (legacy HMAC minting)                               | Raw 32-byte Ed25519 private seed encoded as unpadded URL-safe base64. When set with a key ID, new access and MFA challenge tokens use Ed25519.                                                                                 |
| `FLUCTARA_TOKEN_SIGNING_KID`         | unset                                                     | Active key identifier (1--64 letters, digits, `.`, `_`, or `-`) placed in each protected token header.                                                                                                                         |
| `FLUCTARA_TOKEN_VERIFY_KEYS`         | active public key derived locally                         | Optional JSON object mapping retired or verify-only `kid` values to raw 32-byte Ed25519 public keys in unpadded URL-safe base64.                                                                                               |
| `FLUCTARA_TOKEN_ACCEPT_LEGACY_HMAC`  | `true`                                                    | Accept old two-part HMAC tokens during the bounded rotation window. Set to `false` only after their maximum lifetime has elapsed.                                                                                              |
| `FLUCTARA_OPERATOR_USERS`            | unset (no operators)                                      | Comma-separated user IDs permitted to query the authentication audit endpoint and other operator-only surfaces. The empty default fails closed.                                                                                |
| `FLUCTARA_WEBAUTHN_RP_ID`            | `localhost` in development; required in production        | Bare relying-party domain bound into passkey credentials, for example `fluctara.com`. Do not include a scheme, port, or path.                                                                                                  |
| `FLUCTARA_WEBAUTHN_ORIGIN`           | `http://localhost` in development; required in production | Exact browser origin accepted during passkey verification, for example `https://app.fluctara.com`. HTTPS is mandatory outside localhost; the host must equal or be below the RP ID.                                            |
| `FLUCTARA_WEBAUTHN_RP_NAME`          | `Fluctara`                                                | Human-readable relying-party name shown by browsers and authenticators during passkey registration.                                                                                                                            |
| `FLUCTARA_WEBAUTHN_ALLOWED_ORIGINS`  | primary `FLUCTARA_WEBAUTHN_ORIGIN` only                   | Optional comma-separated allow-list of additional HTTPS subdomain origins and native Android `android:apk-key-hash:<base64url-sha256>` origins permitted for WebAuthn ceremonies.                                             |
| `FLUCTARA_WEBAUTHN_MDS3_POLICY_PATH` | unset                                                     | Optional path to a reviewed offline FIDO2 MDS3 metadata JSON file (requiring sequence `no`, `nextUpdate` expiry, and full `statusReports` evaluation) used without runtime network access.                                    |
| `FLUCTARA_WEBAUTHN_MDS3_POLICY_SHA256` | unset                                                   | Optional 64-character SHA-256 hex digest pinning the offline MDS3 metadata file bytes (required in production unless a signed envelope verification key is configured).                                                        |
| `FLUCTARA_WEBAUTHN_MDS3_HMAC_KEY`    | unset                                                     | Optional HMAC-SHA256 secret authenticating signed offline MDS3 JSON envelopes (`payload`, `signature_alg`, `signature`).                                                                                                      |
| `FLUCTARA_WEBAUTHN_MDS3_PUBLIC_KEY_PEM` / `_PATH` | unset                                        | Optional PEM public key (inline or file path) authenticating Ed25519, ES256, or RS256 signed offline MDS3 envelopes.                                                                                                           |
| `FLUCTARA_WEBAUTHN_MDS3_MIN_NO`      | unset                                                     | Optional minimum MDS3 BLOB sequence number (`no >= 1`) enforcing anti-rollback across restarts.                                                                                                                                |
| `FLUCTARA_WEBAUTHN_DEFAULT_TENANT_PROFILE` | unset                                               | Optional server-authoritative default tenant profile assigned to newly created accounts (independent of user-editable preferences).                                                                                            |
| `FLUCTARA_WEBAUTHN_MDS3_REQUIRED_TENANTS` | unset                                                | Optional comma-separated server-authoritative tenant profiles (for example `clinical,research`, or `*` for all accounts) requiring direct per-AAGUID X.509 certified MDS3 attestation on passkey enrolment. While named profiles are set, a failed ORM tenant lookup refuses passkey registration and recovery with `503` instead of skipping a tenant's policy.                    |
| `FLUCTARA_WEBAUTHN_ALLOWED_AAGUIDS`  | unset                                                     | Optional comma-separated canonical UUID allow-list of permitted authenticator AAGUIDs (evaluated alongside authenticated MDS3 metadata and per-AAGUID X.509 roots); fails closed on malformed UUIDs or the all-zero AAGUID.     |

## Database Configuration

**In-memory auxiliary stores (default):** with no `FLUCTARA_DB_PATH` set, auth-related auxiliary stores use `:memory:` for local test isolation. Production must set explicit file paths.

**SQLite (development):**

``` bash
export FLUCTARA_DB_PATH="./fluctara.db"
```

**SQLite (production):**

``` bash
export FLUCTARA_DB_PATH="/var/lib/fluctara/app.db"
export FLUCTARA_DB_URL="sqlite:////var/lib/fluctara/app.db"
export FLUCTARA_AUTH_DB_PATH="/var/lib/fluctara/auth.db"
export FLUCTARA_BILLING_DB_PATH="/var/lib/fluctara/billing.db"
export FLUCTARA_MAIL_DB_PATH="/var/lib/fluctara/mail.db"
export FLUCTARA_RIGHTS_DB_PATH="/var/lib/fluctara/rights.db"
export FLUCTARA_DELIVERY_DB_PATH="/var/lib/fluctara/delivery.db"
export FLUCTARA_EVIDENCE_GRAPH_DB_PATH="/var/lib/fluctara/evidence-graph.db"
export FLUCTARA_PRIVACY_HMAC_KEY="<at-least-32-random-bytes>"
export FLUCTARA_PRODUCTION="true"
export FLUCTARA_MAIL_TRANSPORT="sink"
export FLUCTARA_MAIL_ALLOW_REAL_SEND="false"
export FLUCTARA_IMAP_ALLOW_REAL_POLL="false"
export FLUCTARA_MAIL_READINESS_REPORT_PATH="/var/backups/fluctara/evidence/mail-readiness.json"
```

Auth state follows `FLUCTARA_AUTH_DB_PATH`. When `FLUCTARA_PRODUCTION=true`, `FLUCTARA_AUTH_DB_PATH`, `FLUCTARA_BILLING_DB_PATH`, `FLUCTARA_MAIL_DB_PATH`, `FLUCTARA_RIGHTS_DB_PATH`, `FLUCTARA_DELIVERY_DB_PATH` and `FLUCTARA_EVIDENCE_GRAPH_DB_PATH` must all be explicit; the service refuses implicit sibling database paths. Production also refuses a missing or shorter-than-32-byte `FLUCTARA_PRIVACY_HMAC_KEY` when the rights or either evidence authority is initialised.

## Auth Token Signing and Rotation

With no Ed25519 private key configured, Fluctara preserves legacy HMAC minting so an upgrade does not invalidate live sessions before an operator coordinates the fleet. Configure the private seed and `kid` together to begin minting the new three-part format. Startup rejects partial keys, malformed key maps, a public key that conflicts with the active private key, and disabling legacy verification before an Ed25519 signer exists.

Generate the raw key material into a root-readable file rather than terminal or shell history output:

``` bash
umask 077
/opt/fluctara/app/.venv/bin/python - <<'PY' > /root/fluctara-token-key.env
import base64
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

key = Ed25519PrivateKey.generate()
encode = lambda raw: base64.urlsafe_b64encode(raw).decode().rstrip("=")
print("FLUCTARA_TOKEN_SIGNING_KID=auth-2026-07")
print("FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY=" + encode(key.private_bytes_raw()))
print("PUBLIC_KEY=" + encode(key.public_key().public_bytes_raw()))
PY
```

Copy the two `FLUCTARA_*` lines into the protected service environment. The `PUBLIC_KEY` line is distribution material, not a service variable by itself; verification-only adapters receive it in a quoted map such as `FLUCTARA_TOKEN_VERIFY_KEYS='{"auth-2026-07":"<PUBLIC_KEY>"}'`.

For rotation, retain the previous public key in `FLUCTARA_TOKEN_VERIFY_KEYS`, install a new private seed and `kid` on minting services, distribute the new public key to verification-only adapters, and restart the coordinated fleet. Leave legacy HMAC acceptance enabled until at least the maximum old access/MFA token lifetime has passed; then set it to `false` and restart. Never distribute the private seed to verification-only adapters.

Billing state follows `FLUCTARA_BILLING_DB_PATH` when it is set. When it is not set, checkout sessions, local subscriptions, invoices, granted-access entitlements, and webhook ledgers fall back to `billing.db` beside `FLUCTARA_DB_PATH`. With no application DB path configured, auxiliary stores use `:memory:` for local test isolation only.

One-time programme checkout is fail-closed to the explicitly selected Polar environment. `FLUCTARA_COMMERCE_CHECKOUT_ENVIRONMENT` defaults to `sandbox`; set it to `production` only with the matching production token, webhook secret, products, and approved publication. Set `FLUCTARA_COMMERCE_POLAR_ACCESS_TOKEN` and `FLUCTARA_COMMERCE_POLAR_WEBHOOK_SECRET` from that protected environment, plus a JSON local-SKU mapping in `FLUCTARA_COMMERCE_POLAR_PRODUCTS_JSON`. The mapped Polar products must already exist; Fluctara never creates or changes them. The adapter refuses the wrong API and checkout-host pair for the selected environment. `FLUCTARA_COMMERCE_CHECKOUT_SUCCESS_URL` and `FLUCTARA_COMMERCE_CHECKOUT_RETURN_URL` must be fixed HTTPS URLs. The success redirect is informational and cannot grant access.

Paid asset delivery additionally requires either `FLUCTARA_COMMERCE_ASSET_ROOT` as an absolute protected directory (for example `/srv/fluctara-paid-media`) or the complete provider-neutral S3-compatible bucket configuration (`FLUCTARA_COMMERCE_OBJECT_ENDPOINT`, `FLUCTARA_COMMERCE_OBJECT_REGION`, `FLUCTARA_COMMERCE_OBJECT_BUCKET`, `FLUCTARA_COMMERCE_OBJECT_PREFIX`, `FLUCTARA_COMMERCE_OBJECT_ACCESS_KEY`, `FLUCTARA_COMMERCE_OBJECT_SECRET_KEY`, and optional `FLUCTARA_COMMERCE_OBJECT_URL_TTL_SECONDS` in `60..900`); configuring both custody modes simultaneously fails closed. Under `FLUCTARA_COMMERCE_ASSET_ROOT`, each regular file is addressed as `<root>/<first-two-sha256-characters>/<sha256>`. Ticket issuance fails closed when the selected custody source is absent, relative, missing the object or file, or disagrees with the catalogue byte length or digest. The custody store contains immutable assets only; the database stores delivery state and bearer-token digests, never bearer values. Passwordless sales additionally require `FLUCTARA_COMMERCE_DELIVERY_ASSETS_JSON` as the complete SKU-to-asset-list mapping, `FLUCTARA_COMMERCE_TOKEN_SECRET` for encrypted guest custody and domain-separated signed tickets, and fixed HTTPS directories in `FLUCTARA_COMMERCE_PURCHASE_ACCESS_URL` and `FLUCTARA_COMMERCE_PURCHASE_DOWNLOAD_URL`. Keep all custody and signing values server-only.

After setting the application database path, run migrations explicitly:

``` bash
alembic upgrade head
```

## Middleware Defaults

These defaults are applied by `create_app()`. The purchase budgets can be overridden with the named server-only environment variables:

| Setting                                                 | Default                  | Description                                                     |
|---------------------------------------------------------|--------------------------|-----------------------------------------------------------------|
| Rate limit                                              | 30 req/60s               | Applied to `/api/v1/audio/*` endpoints                          |
| `FLUCTARA_PURCHASE_RATE_LIMIT_REQUESTS`                 | 10 req/300s per client   | Shared by guest checkout creation, form checkout and recovery    |
| `FLUCTARA_PURCHASE_GLOBAL_RATE_LIMIT_REQUESTS`          | 100 req/300s per process | Aggregate guest checkout and recovery budget                    |
| Withdrawal form                                         | 60 req/300s per client   | Fixed; no budget is shared with purchases or other clients      |
| `FLUCTARA_PURCHASE_DELIVERY_RATE_LIMIT_REQUESTS`        | 60 req/60s per client    | Shared by passwordless download authorisation and byte delivery |
| `FLUCTARA_PURCHASE_DELIVERY_GLOBAL_RATE_LIMIT_REQUESTS` | 600 req/60s per process  | Aggregate protected-delivery budget                             |
| Body size limit                                         | 1 MB                     | Maximum request body size                                       |
| HSTS                                                    | Enabled                  | Strict-Transport-Security header                                |
| Security headers                                        | Full set                 | X-Frame-Options, CSP, X-Content-Type-Options                    |

`FLUCTARA_PURCHASE_RATE_LIMIT_WINDOW_SECONDS` and `FLUCTARA_PURCHASE_DELIVERY_RATE_LIMIT_WINDOW_SECONDS` override the two window lengths. These in-memory budgets are process-local; multiplying API workers multiplies the aggregate deployment capacity.

## Audio Defaults

| Setting           | Default  | Description                   |
|-------------------|----------|-------------------------------|
| Sample rate       | 44100 Hz | CD-quality audio output       |
| Bit depth         | 16-bit   | WAV output format             |
| Carrier frequency | 400 Hz   | Default binaural carrier      |
| Beat frequency    | 10 Hz    | Default binaural beat (alpha) |
| Noise amplitude   | 0.15     | Default noise mix level       |

## EVS Configuration

Sign in and open the `/ws/evs` WebSocket. Send this JSON object as one text
message. Set `sample_rate` to the EEG stream's actual rate in hertz (64 to
4,096). At 256 Hz the requested five seconds correspond to 1,280 samples.
The scorer rounds that count up to the next power of two for the FFT.
The first score therefore needs 2,048 samples, or eight seconds of signal.

``` json
{
  "action": "configure",
  "sample_rate": 256.0,
  "window_seconds": 5.0,
  "update_interval_ms": 500,
  "artifact_threshold_uv": 150.0,
  "target_hz": 10.0
}
```

Wait for the server's reply on the same connection.

``` json
{"type": "configured", "target_hz": 10.0, "sample_rate": 256.0}
```

This creates a scorer for that connection. Reconnecting or sending another
valid `configure` message starts with a fresh scorer. Keep the same socket
open for the baseline and the session.

Sending EEG voltages in `baseline_data` or `samples` requires the account's
explicit `PUR-BIOMETRIC` choice. Withdrawing it discards the scorer. Once
consent is granted again, configure a new scorer before sending readings.

See the [EVS API](../api/evs.md) for the full message sequence and parameter
ranges, and [Entrainment Verification Score](../theory/evs.md) for the calculation.
