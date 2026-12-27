# Fluctara Threat Model

Scope: the Fluctara backend — Python API (`src/fluctara/`), Rust workspace
(`fluctara-rs/`), CI/CD (`.github/workflows/`), and the production host, a
netcup VPS in Germany with Caddy terminating TLS in front of uvicorn on
127.0.0.1. The Next.js frontend lives in a
separate repository with its own policy.

## Known gaps first (open risk register)

These are accepted, tracked, and owner-gated — not silently absent:

| # | Gap | Severity | Status |
| --- | --- | --- | --- |
| G1 | **Compat-surface mock-PHI in process memory.** `therapycompat`, `healthanalyticscompat`, `clinicalcorecompat` (plus smaller stores in clinical compat and the per-account simulated CGM stream) hold clinical-shaped data in unencrypted in-process dicts — no persistence, no encryption at rest, no audit trail, lost on restart. | High for real-PHI use; the platform is NOT cleared for real patient data (see README disclaimer) | Architectural capstone pending owner design decision |
| G2 | **The API surface is public.** The source is public, so the route map and the model schemas are too. The website and the production host serve no OpenAPI document (`/openapi.json` and `/docs` answer 404, checked 2026-12-22). This discloses the feature map, not data; access control must never rely on an unknown route. | Low | Accepted; the owner published the repository |
| G3 | **Cross-tenant authorisation (BOLA)** on per-object compat surfaces keyed by a caller-supplied id — an *authenticated* caller acting on another tenant's object. The global `AuthMiddleware` authenticates every non-exempt route (so none of these are anonymously reachable — verified), but it does NOT check ownership. Confirmed + fixed: `partnerscompat` (any authed caller could rotate another partner's API key — owner-scoped 2026-07-13), `collabmsgcompat GET /presence/{user_id}` (channel-scoped 2026-07-13). Marketplace `helpful` vote-stuffing (abuse-control, not BOLA) remediated 2026-07-13: the native route dedups one vote per user per review (token-bound voter, `review_vote` claim entity, voters never serialised) and a shared per-IP rate limit throttles BOTH the native and the contract-locked compat vote routes at transport level. NOT gaps: tenant-global operator config (`globalcompat`, `notificationscompat` templates/escalation) is authenticated-by-design and shared; `webxr`/`hub` rooms are intentionally shared among authenticated holders of the opaque id (documented contract); compat `collections` mirror body-attribution by contract while the native route binds the curator from the token. | Medium (authenticated BOLA only) | Confirmed per-object surfaces owner-scoped; identity-only surfaces need no further gate |
| G4 | `scipcompat` is an intentionally PHI-insecure contract shim (documented in its module docstring). | High if misused | Do not deploy for real patient data; inherited caveat |
| G5 | Server bind default is `0.0.0.0` (deploy default; reviewed bandit B104 with reason). Production binds uvicorn to 127.0.0.1 behind Caddy+TLS on the same host. | Low | Accepted with nosec reason |
| G6 | Signed packages are not published: the workflow in [provenance.md](provenance.md) signed those of v0.4.1 and v0.4.2, but keeps them for 14 days only. Releases carry source, and no package index holds `fluctara` (checked 2026-12-27). | Low today | Publication on a package index starts with version 1.0 |

## Assets

1. **User data**: accounts (SQLite via SQLAlchemy ORM at `/var/lib/fluctara`),
   session/biometric-shaped research data, questionnaire outcomes (PHQ-9,
   GAD-7, ISI — research collection only).
2. **Secrets**: JWT auth secret, role-mailbox SMTP credentials, Stripe keys,
   Terra webhook signing secret — all environment-only, root-owned
   `/etc/fluctara/fluctara.env` on the host; never in the repo (grep-gated at
   commit time).
3. **Integrity of the engine**: the Rust workspace (audio synthesis, SCPN
   physics, EVS scoring) is public under AGPL-3.0-or-later. What needs
   protection is that the code people run is the code that was reviewed.
4. **Availability** of the production API (`api.fluctara.com`).

## Adversaries and controls

### A1 — Anonymous internet caller

Controls: the global `AuthMiddleware` rejects any request to a non-exempt
path without a valid bearer/cookie token with 401 before it reaches a
handler — the primary control (exempt set is small and deliberate: health,
auth, signed audio stream, Stripe webhook, a few public reference
catalogues, docs). Per-handler identity (`Depends(get_current_user_id)` /
`_user_id` / `request.state.user_id`) is layered on top as defence-in-depth
and to make the requirement explicit in the public OpenAPI schema; the
2026-07 E2E authz campaign verified every per-user/PHI surface returns 401
to an anonymous caller (evidence: `tests/integration/test_*_authz.py`);
`RateLimiterMiddleware` on the auth and audio prefixes and (one shared
per-IP budget) on both review helpful-vote route families, all keyed per
client network (IPv4 address, IPv6 /64) and, behind a trusted proxy, on the
nearest untrusted `X-Forwarded-For` hop rather than the client-supplied leftmost one; `QuotaManagerMiddleware` daily request budgets per
authenticated account at its billing tier and, for anonymous traffic, per client network (IPv4
address, IPv6 /64) rather than one shared bucket, with the liveness probe and the
signature-verified payment webhooks never metered;
`InputValidatorMiddleware` (1 MiB body cap, enforced while the body is read, so a chunked body
that declares no length is refused at the cap instead of being buffered whole); `SecurityHeadersMiddleware`
(HSTS on); TLS via Caddy with automatic ACME certificates.

### A2 — Authenticated cross-tenant abuser (BOLA/IDOR)

Controls: owner-scoped reads/writes (foreign or unknown ids are
indistinguishable 404s), per-caller namespaces for caller-chosen ids (keyed
`(user_id, resource_id)` — kills squatting and existence oracles), OAuth
callbacks are refused with 501 and create no token. Regression-pinned by dedicated authz
suites per module. Residual: G3 candidates above.

### A3 — Webhook forger / machine ingress

Controls: Terra webhook is fail-closed — absent signing secret raises
`WebhookConfigurationError` → 503 (server misconfig), present secret
requires a matching HMAC-SHA256 or the payload is rejected 400 before any
processing. Pinned by unit + integration tests with genuine HMACs.

### A4 — Supply-chain (compromised dependency or action)

Controls: every GitHub Action SHA-pinned (tag-resolved and verified at
source); CI installs are hash-locked (`requirements/ci/requirements-ci-py3.{14,15}.txt`,
`--require-hashes`); `Cargo.lock` committed; `pip-audit` + `cargo audit` +
`bandit` (medium+ gate) in CI; Python locks refreshed and audited locally on a
monthly cadence (`docs/trust/sbom/README.md`); Dependabot majors are migrated, not
auto-merged; fleet Tier-0 rule: version pins/digests verified at source
before landing.

### A5 — Network MitM

Controls: TLS enforced (HSTS), Caddy-managed ACME certificates, webhook HMAC
independent of transport. Internal traffic is same-host (uvicorn on 127.0.0.1
behind Caddy).

### A6 — Host compromise / operational failure

Controls: root-only env file for secrets, non-root service user
(`fluctara`), a manual host snapshot before risky deploys while the
scheduled dump is paused, Alembic run only under the service environment and
a `/ready` check after every restart, mail delivery
sink-gated until an evidence-backed readiness report exists (no accidental
live mail). Residual: single-host deployment — availability is best-effort
(one VPS, no HA), accepted at this stage.

### A7 — Malicious or careless contributor

Controls: trunk-based with local gate chain (`tools/preflight.py` mirrors
CI: pre-commit, ruff, mypy src-strict, bandit, pytest including the TestClient
end-to-end files, the real-browser smoke with skips treated as failures, cargo
fmt/clippy/test), pre-commit-audit rules (SPDX headers, no unreasoned
suppressions, no credentials in diffs), commit-time fabrication gate for
digests/CVEs/pins. Secrets: hosted secret scanning runs only while the
repository is public, so the `secret-scan` CI job scans the whole history with
gitleaks v8.30.1 on every push and proves a planted token still fails it, and
the tracked pre-commit hook scans each staged change with the same rules.

### A8 — Client-local opt-in acoustic breath capture (`/breathe`)

- **Covert or lingering microphone capture during navigation/errors:** Mitigated
  by explicit opt-in activation (`video: false`) and a single `AbortSignal`-backed
  startup/session lifetime across `getUserMedia`, `AudioContext` construction,
  `verifyRuntimeModule`, and `audioWorklet.addModule`. Route unmount, user Stop,
  cancel, or mid-startup error stops every `MediaStreamTrack` and closes the
  `AudioContext` even when module fetches resolve late.
- **Raw audio exfiltration or unintended speaker feedback:** Mitigated by
  processing exclusively inside an integrity-verified local `AudioWorklet`
  (`breath-mic-worklet.js`), routing worklet output through a zero-gain sink,
  and never uploading raw PCM or persisting microphone buffers.
- **Spoofed or noisy acoustic breath escalating into sub-cycle stimulation:**
  Mitigated by clamping worklet trust strictly to `tier2_macro_control` or
  `tier3_observational` (never Tier-1), attaching explicit 25 ms timing
  uncertainty in canonical `fluctara.frame.v1` frames, failing closed to
  `tier3_observational` on silence/noise/clipping, and bounding opt-in `/breathe`
  pacer cadence adaptation to ±15% macro tempo only.

## Out of scope

Frontend repo internals beyond documented client-backend and SensorBus trust
boundaries, user-device OS security, third-party device-cloud breaches
(no device-cloud client is wired today: OAuth callbacks are refused with 501,
no provider token is exchanged or held, and Dexcom credentials are never
accepted; Terra reaches the server only through signed inbound webhooks).

## Review cadence

Re-review on: any new ingress (webhook/OAuth provider), any change to auth
middleware or deps, the mock-PHI capstone landing, first public release.
