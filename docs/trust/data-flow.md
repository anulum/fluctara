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
            H[Per-handler identity<br/>Depends(get_current_user_id)]
            E[Domain engines<br/>37 ORM-backed + in-memory compat]
            R[Rust FFI<br/>fluctara-python via maturin]
        end
        DB[(SQLite<br/>/var/lib/fluctara<br/>auth · ORM · mail outbox)]
        BK[(Backups<br/>/var/backups/anulum · /var/backups/fluctara)]
        ENVF[/etc/fluctara/fluctara.env<br/>root-only secrets/]
    end

    subgraph Egress
        SMTP[WebHouse SMTP<br/>gated, evidence-required]
        STR[Stripe<br/>billing]
        DEV[Device clouds<br/>none wired today]
        SW[NOAA SWPC · USGS<br/>space-weather collectors]
    end

    U -->|HTTPS + Bearer JWT| N --> MW --> H --> E
    T -->|HTTPS + HMAC| N
    E <--> DB
    E --> R
    DB --> BK
    E -->|outbox drain, systemd timer| SMTP
    E --> STR
    E <--> DEV
    SW --> E
```

## Ingress

| Channel | AuthN | Notes |
| --- | --- | --- |
| REST `/api/v*` | Bearer JWT per handler; auth endpoints (login/register/refresh) and apikey validation are deliberately token-free | 2,075 operations; anonymous → 401 on per-user surfaces (authz suites) |
| WebSocket `/ws/*` | Token-carrying subscribe flows (`ws/auth`) | 25 endpoints |
| Terra webhook | HMAC-SHA256, fail-closed (no secret → 503; bad signature → 400) | machine-to-machine, no user token by design |
| OAuth callbacks (wearables, Huawei) | refused with 501 — no provider `code` exchange is integrated | no token is created or stored |

## Data at rest

| Store | Content | Protection |
| --- | --- | --- |
| SQLite (`/var/lib/fluctara`) | accounts, ORM engine state (37 engines), durable mail outbox | filesystem perms (service user), host FDE not assumed — single-tenant host |
| Backups (`/var/backups/anulum`, `/var/backups/fluctara`) | host dump snapshots (scheduled dump paused; taken manually before risky deploys), mail-readiness evidence | root-managed |
| **In-process dicts (compat modules)** | mock-PHI-shaped demo/clinical state | **NONE — gap G1 in the threat model; not for real patient data** |
| `/etc/fluctara/fluctara.env` | JWT secret, SMTP, Stripe, Terra secrets | root-only, never in repo |

## Egress

| Destination | Payload | Gate |
| --- | --- | --- |
| WebHouse SMTP | transactional mail from role mailboxes | durable outbox → oneshot drain; REAL send requires seed-send evidence + role-mailbox inventory + legal review in a passing `fluctara ops mail-readiness` report; until then deterministic `sink:` records, zero network |
| Stripe | checkout/webhook billing events | live mode only with SDK + keys present; demo fallback otherwise |
| Device clouds (Terra, Dexcom, LibreLink, Garmin/Whoop/Polar/…) | none — no device-cloud client is wired; provider operations answer 501 | nothing leaves the box |
| NOAA SWPC / USGS | none (read-only collectors IN) | public data sources |

## What never leaves the box

JWT secret and all credentials (env-only), any OAuth token (none is stored today), SQLite
files (except into local backups), the Rust engine internals. The public
artefact of every push is the OpenAPI schema on GitHub Pages (gap G2 —
schema, never data).
