<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Data flow
-->

# Fluctara Data Flow

Where data enters, moves, rests, and leaves the backend. Companion to
[threat-model.md](threat-model.md) and the GDPR
[RECORD_OF_PROCESSING_ACTIVITIES.md](../../RECORD_OF_PROCESSING_ACTIVITIES.md).

```mermaid
graph LR
    subgraph Clients
        U[User clients<br/>app.fluctara.com / SDKs]
        T[Terra webhook<br/>HMAC-SHA256 signed]
    end

    subgraph "netcup host, Germany (api.fluctara.com)"
        N[Caddy + TLS<br/>automatic ACME]
        subgraph "FastAPI (uvicorn, non-root)"
            MW[Middleware stack<br/>RequestID → AccessLog → CORS →<br/>RateLimiter(auth) → Auth(JWT) →<br/>QuotaManager → InputValidator(1MiB) →<br/>SecurityHeaders(HSTS) → FrontendCompat]
            V[Tracker notice verification]
            H[Per-handler identity<br/>Depends(get_current_user_id)]
            E[Domain engines<br/>37 ORM-backed + in-memory compat]
            R[Rust FFI<br/>fluctara-python via maturin]
        end
        DB[(SQLite<br/>/var/lib/fluctara<br/>auth · ORM · mail outbox)]
        BK[(Backups<br/>/var/backups/anulum · /var/backups/fluctara)]
        ENVF[/etc/fluctara/fluctara.env<br/>root-only secrets/]
    end

    subgraph "External services"
        SMTP[WebHouse SMTP<br/>gated, evidence-required]
        POL[Polar Software<br/>seller, checkout and payment]
        DEV[Device clouds<br/>Google Health · Oura · WHOOP · Withings · Polar<br/>off until the operator configures one]
        SW[NOAA SWPC · USGS<br/>space-weather collectors]
    end

    U -->|HTTPS + Bearer JWT| N --> MW --> H --> E
    MW -->|Tracker notice| V -->|Request a new scan| E
    T -->|HTTPS + HMAC| N
    E <--> DB
    E --> R
    DB --> BK
    E -->|outbox drain, systemd timer| SMTP
    E --> POL
    E -->|Reading request| DEV
    DEV -->|Saved readings| E
    DEV -->|Tracker notices| N
    SW --> E
```

## Ingress

| Channel | AuthN | Notes |
| --- | --- | --- |
| REST `/api/v*` | Bearer JWT per handler; auth endpoints (login/register/refresh) and apikey validation are deliberately token-free | anonymous → 401 on per-user surfaces (authz suites) |
| WebSocket `/ws/*` | Token-carrying subscribe flows (`ws/auth`) | 24 endpoints |
| Terra webhook | HMAC-SHA256, fail-closed (no secret → 503; bad signature → 400) | machine-to-machine, no user token by design |
| Google Health notices | signature checked against Google's published keys, fail-closed | machine-to-machine; a notice only asks for a new import |
| Oura and WHOOP notices | HMAC-SHA256 over timestamp and body, at most five minutes old | machine-to-machine; a notice only asks for a new import |
| Withings notices | a secret in the callback address, one per connection; Withings does not sign the body | machine-to-machine; a notice only asks for a new import |
| Polar notices | HMAC-SHA256 over the body; before the signing key is installed only the set-up PING is answered | machine-to-machine; a notice only asks for a new import |
| Tracker callbacks (Google Health, Oura, WHOOP, Withings, Polar) | The signed-in user submits a code and a single-use state for their account. | The server checks the import permission. A missing provider configuration returns 501. |
| Legacy wearable callbacks | The compatibility routes refuse the exchange with 501. | These routes create no token. |

## Data at rest

| Store | Content | Protection |
| --- | --- | --- |
| SQLite (`/var/lib/fluctara`) | accounts, ORM engine state, durable mail outbox | filesystem perms (service user); stores with health data seal their records with AES-256-GCM ([database architecture](../manual/architecture/database.md)); host FDE not assumed — single-tenant host |
| Backups (`/var/backups/anulum`, `/var/backups/fluctara`) | host dump snapshots (scheduled dump paused; taken manually before risky deploys), mail-readiness evidence | root-managed |
| **In-process dicts (compat modules)** | mock-PHI-shaped demo/clinical state | **NONE — gap G1 in the threat model; not for real patient data** |
| Tracker storage | Linked account credentials, import position, observations and digests of deleted source records | The server seals these records under the account. The database does not hold the encryption key. |
| `/etc/fluctara/fluctara.env` | JWT secret, SMTP, Stripe, Terra and configured tracker application secrets | Only the host administrator can read the file. |

## Egress

| Destination | Payload | Gate |
| --- | --- | --- |
| WebHouse SMTP | transactional mail from role mailboxes | durable outbox → oneshot drain; REAL send requires seed-send evidence + role-mailbox inventory + legal review in a passing `fluctara ops mail-readiness` report; until then deterministic `sink:` records, zero network |
| Polar Software (seller) | product, order reference and return address when a checkout starts, with the account identifier or, for a purchase without an account, the buyer's email address; the buyer enters the payment details there | configured provider and product; signed notices come back about the order, the payment and the refund |
| Stripe | none | adapter in the code, switched off |
| Google Health, Oura, WHOOP, Withings, Polar | The selected provider receives its credentials, the requested data types and any supported time range. Withings receives a callback address. Polar receives a random member identifier. | A reading request needs a configured provider, a linked account and its current import permission. The server sends no readings back. |
| Other device clouds (including Terra, Dexcom, Garmin and Huawei) | The tracker has no outbound import for these providers. | The separate Terra webhook accepts incoming notices. |
| NOAA SWPC / USGS | none (read-only collectors IN) | public data sources |

## Saved tracker readings

The account holder chooses the source and observation types, then signs in
with the provider. The server binds the connection to that permission.
A change notice can request another scan. The next authenticated sync
checks the original permission before importing observations. The notice
itself cannot add or erase a reading.

A late upload can change a completed hour in Google Health. A sync under
the original permission updates the average heart rate for that UTC hour
in place. If the user deleted the reading, the tracker recognises its
source record and skips it.

| User action | Effect |
| --- | --- |
| Withdraw an import permission | Stop imports under that permission. Keep earlier readings. |
| Disconnect | Remove local access first. Then request revocation or deregistration where supported. Withings users also unlink the app at Withings. |
| Delete an imported reading | Remove that reading and retain a sealed digest of its source key to prevent reimport. |
| Erase the account | Remove the account’s imported readings, connection records, pending notices and deletion digests. |

Remote cleanup can require a provider request even after permission ends.
For example, a disconnect can renew an expired access token solely to
revoke access or cancel notices. The server does not save the replacement
token for another sync. See the [tracker API](../manual/api/wellness-tracker.md)
for provider-specific steps.

## Client-local opt-in acoustic breath sensing (`/breathe`)

The browser client offers an optional, zero-hardware acoustic breath-phase
sensor (`public/breath-mic-worklet.js` + `src/lib/sensors/acoustic-breath.ts`):

| Stage | Boundary & Guarantee |
| --- | --- |
| Activation | Strictly opt-in via explicit user gesture; requests audio-only capture (`video: false`, no camera permission). |
| Module verification | Before `AudioWorkletNode` registration, the browser fetches and SHA-256 verifies the immutable content-hashed `breath-mic-worklet` module against `/module-integrity.json`; any digest mismatch aborts capture and releases the microphone immediately. |
| Local processing & echo mute | 200–2400 Hz airflow envelope extraction and periodicity gating run exclusively inside the browser `AudioWorklet` thread. Worklet output is muted through a zero-gain node so microphone audio is never echoed to speakers. |
| Retention & egress | Raw microphone PCM is never stored on disk, never placed in browser storage, and never transmitted to the backend or any third party. |
| Derived telemetry & SensorBus boundary | Only scalar derived measurements (`respiration.phase`, `respiration.rate`, periodicity SNR, quality annotations) are emitted as canonical `fluctara.frame.v1` `SignalFrame` records (`privacy_class: "health"`, `uncertainty_ns: 25_000_000`) onto the in-browser `LocalAcousticBreathBus` consumed by `/breathe`. Trust is strictly capped at `tier2_macro_control` (bounded ±15% opt-in macro pacer cadence) or `tier3_observational` (on low SNR, silence, or clipping) and never escalates to Tier-1 sub-cycle phase locking. Any future remote transport requires explicit caller-supplied `AuthorizationReference` objects matching `schemas/fluctara.frame.v1.schema.json`. |
| Stop, navigation & error teardown | One `AbortSignal`-backed lifetime governs `getUserMedia`, `AudioContext` creation/resume, module integrity verification, and `addModule`. Clicking Stop, cancelling startup, navigating off `/breathe`, or hitting any startup error immediately stops every `MediaStreamTrack` (`readyState === "ended"`), closes the `AudioContext`, and clears the local bus consumer. |

## Local data and credentials

The server keeps its JWT signing secret and database encryption key local.
Only local backups receive copies of the database files. The Rust engine
runs on the server. The browser keeps raw microphone audio on the device.
Publishing the website includes neither an OpenAPI schema nor any user
records (see G2 in the [threat model](threat-model.md)).

The server sends each provider’s tokens only to that provider.
It stores the account tokens separately from the operator’s application secrets.
