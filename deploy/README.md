<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Deployment guide
-->

# Fluctara Deployment — shared production host

## The host

Since 2026-11-16 the backend runs on a netcup VPS (4 vCPU, 8 GB RAM, Ubuntu 24.04)
that it shares with two other services. The host operator owns the baseline: the
Caddy TLS proxy, the firewall, SSH access and host-level backups. FLUCTARA owns its
user, application tree, data, environment file and systemd units.

| Concern | On the host |
| --- | --- |
| API service | `fluctara.service`: uvicorn on `127.0.0.1:8000`, `--proxy-headers --forwarded-allow-ips=127.0.0.1 --timeout-keep-alive 130 --ws-max-size 8388608` |
| Resource limits | `MemoryHigh=2600M`, `MemoryMax=3G`, `CPUQuota=300%`, `CPUWeight=80`, `IOWeight=60` |
| Mail drain | `fluctara-mail-deliver.timer` (every minute) |
| User statistics | `fluctara-user-statistics.timer` (daily, 00:15 UTC) |
| Consent-proof retention | `fluctara-consent-proof-retention.timer` (daily, 00:45 UTC) |
| TLS proxy site | the frontend repository's `operations/caddy/fluctara.caddy`, installed by the host operator |
| Release record | `/opt/fluctara/app/DEPLOYED_SHA` |

`app.fluctara.com` serves the static app and proxies `/api/` and `/ws/` to the
backend, so the app, its API and the customer-facing purchase routes share one
origin. `api.fluctara.com` stays while providers still call the URLs registered on
it; customer-facing defaults (access links, download tickets, the checkout
confirmation) follow `FLUCTARA_APP_BASE_URL` and therefore the app host.

The Caddy sites reject public requests for `/metrics`. With
`FLUCTARA_METRICS_ENABLED=1`, scrape the loopback backend directly at
`http://127.0.0.1:8000/metrics`. The scrape response is marked `no-store`.
The API proxy on both hosts leaves API responses uncompressed. Responses
to requests carrying FLUCTARA credentials and responses that set cookies
use `private, no-store`.

The host keeps no Git checkout and no repository credentials. Every release is the
exact tree of one published commit, pushed from the canonical local checkout.

## Releasing a backend commit

First publish the commit: `origin/main` must point to it and its hosted CI run must
be green. Record the run ID and conclusion in the release record; the scripts check
the published tip, not CI. Do not release while release scope, backups, migration
rehearsal or operator authority are unresolved. On the Linux release client, set
`TMPDIR` to an existing writable scratch directory on a work volume. The release script resolves this
directory and rejects a root-backed path or a nonpersistent filesystem before
contacting the remote. Set `release_scratch` to that absolute path and
`release_sha` to the full 40-character commit ID. From the canonical checkout:

```bash
TMPDIR="$release_scratch" FLUCTARA_RELEASE_SHA="$release_sha" bash deploy/release.sh
```

`deploy/release.sh`:

1. refuses an ID that is not a commit here or not the tip of `origin/main`;
2. streams `git archive` of that commit to `/opt/fluctara/releases/<sha>` on the
   host and proves the staged tree byte for byte against a SHA-256 manifest made
   locally from the same Git object;
3. runs the staged `deploy/update.sh` — proven equal to the commit's, so an edited
   working copy can never reach production — as a transient host unit
   `fluctara-release-<sha12>-<UTC stamp>` (`systemd-run`, `RemainAfterExit=yes`);
4. polls the unit with short SSH calls (every `FLUCTARA_APPLY_POLL_SECONDS`, 5 by
   default; a failed poll is retried), prints its journal when it ends, stops it,
   and fails unless it exited with status 0.

The apply lives on the host, not in the client: if the client disconnects or is
stopped, the release still runs to completion, and `journalctl -u <unit> -f`
follows it. After `FLUCTARA_APPLY_TIMEOUT_SECONDS` (3600 by default) the client
stops waiting, names the unit and exits non-zero while the unit keeps running.
Keep the client in the foreground anyway: staging (about 36 MB) does depend on it.

`deploy/update.sh` then, as root on the host:

1. re-checks the staged tree against its manifest and classifies the release by
   content (`rsync --checksum --dry-run`);
2. makes a trial backup of all eight databases under `/var/backups/fluctara/trial/`,
   so that a full disk or an unreadable database stops the release before anything
   has changed. The service still writes at this point: never restore from this set;
3. copies the tree of the running release to `/opt/fluctara/app-previous` for
   `deploy/rollback.sh`, provided the service reports that release as ready, then
   syncs the new tree into `/opt/fluctara/app` as the service user; the runtime-only
   paths `.venv`, `.venv-*/`, `fluctara-rs/target/`, `DEPLOYED_SHA`, `__pycache__/`
   and `*.egg-info/` are never touched;
4. installs the hash-pinned runtime dependency set
   (`pip install --require-hashes -r docs/trust/sbom/requirements-runtime-py3.14.txt`) and refreshes the editable
   install without resolving anything anew (`pip install --no-deps -e .`);
5. rebuilds the Rust extension only when something under `fluctara-rs/` changed
   (two cargo jobs at `nice 15`, because the host is shared);
6. rehearses Alembic against restored staging copies, only when
   `src/fluctara/db/migrations/` changed, and dry-imports the app;
7. stops the timers of the mail, statistics and consent-proof jobs, lets a job that
   is already running finish (`FLUCTARA_JOB_TIMEOUT`, 120 seconds by default), and
   stops the service. From here until step 9 the API is down;
8. backs up all eight databases with `fluctara ops sqlite-backup` under
   `/var/backups/fluctara/predeploy/`, deletes the trial set, and runs the live
   migration when step 6 rehearsed one. Nothing writes meanwhile, so the backup holds
   one moment of all databases: this is the restore point of the release. Both backups
   also hold `sessions.db`, `outcomes.db` and `arsis_profiles.db` when the service has
   created them beside `app.db`;
9. records `DEPLOYED_SHA`, starts the service, polls `/ready` through the cold start
   and requires it to report that commit as its `release`;
10. starts the timers it stopped, prints how long the service was stopped, and
    removes the staged tree.

`FLUCTARA_FORCE_RUST=1` and `FLUCTARA_FORCE_MIGRATE=1` override the two skips.
A failure up to step 6, or a job that does not finish in step 7, leaves the old
service running, its timers active and `DEPLOYED_SHA` unchanged; an unhealthy service, or one that reports another release or none, fails the run and
keeps the staged tree for inspection. The service reads `DEPLOYED_SHA` once, at
start, from the root of the tree it was installed from (`FLUCTARA_RELEASE_RECORD`
names another path), and reports `unrecorded` without a well-formed record. The
defaults (`FLUCTARA_DEPLOY_HOST`, `FLUCTARA_SSH_KEY`, the paths) are overridable.

The protected database set includes `app.db` (the SQLAlchemy ORM and commerce
tables), `delivery.db` (the append-only DeliveryReceipt authority),
`evidence-graph.db` (the pseudonymous immutable intervention evidence history),
and `claim-lifecycle.db` (the append-only accountable claim-review authority).
Restore rehearsals keep all four aligned with the auth, billing, mail and rights
databases. The update fails closed when any of the eight paths is missing from
`/etc/fluctara/fluctara.env` and materialises the lazy authorities before the
backup.

Online backup also checks that all source snapshots share a common
instant. A failed snapshot check leaves no copies in the new directory.
Keep step 7 in place because an operation can commit to separate files
at different times. The default backup directory is on this host. To
survive loss of the host, arrange a protected copy on separate storage
and verify a restore there. `FLUCTARA_BACKUP_BASE` selects the backup
directory. It does not arrange replication.

For PostgreSQL, use a direct connection or session pooling for the
container startup migration. Replicas that share a schema wait for its
active writer. Check the migration and the server's `lock_timeout` if
a replica times out. The default wait with no configured timeout is
five minutes. See the [database guide](../docs/manual/architecture/database.md)
for interrupted concurrent index builds.

Take a host snapshot before a release that touches data
(`systemctl start anulum-backup-dump.service`, owned by the host operator).

### When a release fails

A failure after step 7 leaves the service or its timers stopped. The journal of the
release unit names the timers and the backup directory. Nothing is restored by itself:

1. Read the error in `journalctl -u <unit>`.
2. If the backup of step 8 failed, the databases are unchanged. Free the space or
   repair the cause and run the release again; the service stays down until then.
3. If the migration failed or the new release does not become healthy, release a
   corrected commit or return to the previous release as described below.
4. After the service is healthy, start the timers that the journal named, for example
   `systemctl start fluctara-mail-deliver.timer`.

### Returning to the previous release

`deploy/rollback.sh` returns the host to the release that `deploy/update.sh` kept in
`/opt/fluctara/app-previous`. Run it as root on the host:

```bash
FLUCTARA_RESTORE_BACKUP=/var/backups/fluctara/predeploy/<stamp> \
  bash /opt/fluctara/app/deploy/rollback.sh
```

It verifies the named backup set, stops the timers and the service, saves the present
databases under `/var/backups/fluctara/prerollback/`, restores the set, puts the
previous tree and its environment back, starts the service and requires it to report
the previous commit. What was written after the restore point is then only in the
`prerollback` set.

Without `FLUCTARA_RESTORE_BACKUP` the databases stay as they are. When the two
releases have different migrations, the script refuses this until you confirm with
`FLUCTARA_KEEP_DATABASES=1` that the previous release can run on the newer schema.
The release notes say whether it can.

The kept tree is always the last release that reported itself ready. If the script
cannot run, restore by hand: the
[database manual](../docs/manual/architecture/database.md) shows the commands.

## Moving the host to a new Python version

The production interpreter is the floor in `pyproject.toml` (`requires-python`),
at the patch level CI runs; `deploy/python_environment.sh` names it as
`PRODUCTION_PYTHON`. `deploy/update.sh` compares the staged release's floor with the
interpreter of `/opt/fluctara/app/.venv` before anything else and refuses a mismatch,
so a release that raises the floor stops untouched until you ask for the move.

A release that names only a newer patch release, for example 3.14.11 on a host with
3.14.10, installs on the present interpreter and says so in its last line. Patch
releases close vulnerabilities, so ask for the move with that release or run the same
release again with it:

```bash
systemctl start anulum-backup-dump.service           # on the host: its snapshot first
TMPDIR="$release_scratch" FLUCTARA_MOVE_PYTHON=1 FLUCTARA_RELEASE_SHA="$release_sha" bash deploy/release.sh
```

The release then differs from an ordinary one in these points:

- uv, installed from the hash-locked `deploy/requirements-uv.txt`, puts the
  interpreter into `/opt/fluctara/python` and checks the download against its
  published digest. Ubuntu 24.04 ships no CPython 3.14. The interpreter must not lie
  under `/home`: the units set `ProtectHome=true`, so the service could not open it.
- Dependencies, native extension, migration rehearsal and dry import run in a new
  environment `/opt/fluctara/app/.venv-<new version>` against the staged tree. The
  service keeps running on its old source and its old interpreter meanwhile.
- While the service is stopped, the new tree is synced and `.venv` becomes a link to
  the new environment. This needs no network and no build. If `.venv` was a directory,
  it is renamed to `.venv-<old version>` first; if it was a link, the environment it
  named keeps its name.

`deploy/rollback.sh` points the link back to the old environment. Delete the old
environment after the next successful release.

## First provisioning

On a host without FLUCTARA, stage the tree and run the setup from it:

```bash
TMPDIR="$release_scratch" FLUCTARA_STAGE_ONLY=1 FLUCTARA_RELEASE_SHA="$release_sha" bash deploy/release.sh
ssh root@<host> "FLUCTARA_RELEASE_SHA=<sha> FLUCTARA_STAGED_TREE=/opt/fluctara/releases/<sha> \
  bash /opt/fluctara/releases/<sha>/deploy/setup.sh"
```

`deploy/setup.sh` refuses a host that already records `DEPLOYED_SHA`, then installs
the build packages, the `fluctara` user, a Rust toolchain in that user's
home, the application tree, the production CPython through the hash-locked uv
described above in `/opt/fluctara/python`, the venv with the native extension, the data, backup,
log and configuration directories, the environment file (if absent), the database
schema, and the two systemd units with the limits above. It does not touch the TLS
proxy, the firewall or DNS: the host operator installs the FLUCTARA Caddy site and
points `app.fluctara.com` and `api.fluctara.com` at the host.

A release leaves the two units as they are. When `write_units` in `deploy/setup.sh`
has changed, edit the unit on the host and run `systemctl daemon-reload` before the
release restarts the service.

The generated environment file (`root:fluctara`, mode 600) holds separate
32-byte auth, privacy-HMAC and PHI encryption keys, the eight database paths, the
passkey domain and safe mail defaults. For a service on another domain, set
`FLUCTARA_WEBAUTHN_RP_ID` and `FLUCTARA_WEBAUTHN_ORIGIN` before the first person
registers a passkey. A later change makes registered passkeys unusable. Store `FLUCTARA_PHI_ENCRYPTION_KEY` in the protected vault
separately from the database backups and the other keys. Use the original PHI
key when restoring encrypted records. Provisioning keeps any existing
environment file and key. Production startup rejects a missing or blank PHI
key. Check that an existing environment file contains the original key before
starting a new release. Add
the protected Ed25519 signing seed and key ID described in the configuration guide;
never reuse either generated HMAC secret as the Ed25519 seed. Delivery-receipt
integrity uses a domain-separated key derived from the privacy HMAC key. Values
from the vault never enter the repository; the template only names them:

- `FLUCTARA_BILLING_GRANTED_ACCESS` — per-address permanent access as JSON
  (`{"<address>": {"tier": "ENTERPRISE", "reason": "<reason>"}}`), from the vault
  section "FLUCTARA Granted Access". It is read when the billing engine starts;
  a grant resolves once the account with that address is verified.
- `FLUCTARA_OPERATOR_USERS` — comma-separated account IDs with the operator role,
  set after those accounts exist and are verified.
- `FLUCTARA_COMMERCE_ASSET_ROOT` — absolute local paid-media custody directory
  (`/srv/fluctara-paid-media`, `root:fluctara`, mode `0750`), holding immutable
  digest-addressed files (`<root>/<sha256[0:2]>/<sha256>`).

```bash
stat -c '%U:%G %a %n' /etc/fluctara/fluctara.env
# Newly provisioned file: root:fluctara 600 /etc/fluctara/fluctara.env
systemctl restart fluctara
curl -fsS http://127.0.0.1:8000/ready
```

## Service probes

Use `GET /live` to check that the API process responds. It returns HTTP 200
without contacting a dependency. Use `GET /ready` for container checks,
deployment validation and load balancer routing. It returns HTTP 503 until
the database query succeeds, the security-notice worker completes a cycle,
and the Redis subscriber and PING checks pass when Redis is configured.
Studio and render-queue workers are started on demand when work is available.

The older `GET /health` retains its report and HTTP 200 contract. The readiness
response includes the recorded release SHA used by the update script.
`FLUCTARA_HEALTH_URL` remains available to override the update script's
readiness URL.

## Container deployment

Keep the Compose environment file outside the checkout with mode `0600`.
Set `FLUCTARA_AUTH_SECRET`, `FLUCTARA_PRIVACY_HMAC_KEY`, and
`FLUCTARA_PHI_ENCRYPTION_KEY` to independently generated values. Use at least
32 bytes for the privacy HMAC key. Set `FLUCTARA_WEBAUTHN_RP_ID` to the
deployment's bare relying-party domain and `FLUCTARA_WEBAUTHN_ORIGIN` to the
browser-facing HTTPS origin on that domain or one of its subdomains.

```bash
docker compose --env-file /path/to/protected.env up --build -d
curl -fsS http://127.0.0.1:8000/ready
```

Compose binds port 8000 to host loopback. Point the host's TLS reverse proxy
at that socket. Uvicorn trusts forwarded headers from loopback by default.
When the container sees the proxy on a bridge address, set
`FORWARDED_ALLOW_IPS` to the proxy source IP seen by the container. List
individual trusted proxy IPs if needed and keep wildcard trust disabled.

For local development, use `docker-compose.dev.yml` as an explicit overlay.
It disables production mode and mounts a separate data volume. See the
[Docker usage examples](../README.md#docker).

## Mail Outbox Delivery

The API server never sends mail directly; it appends rows to the durable SQLite
outbox. A separate oneshot service drains that outbox through the gated
transport, scheduled by a systemd timer:

| Unit | Role |
| --- | --- |
| `fluctara-mail-deliver.service` | Runs `fluctara ops mail-deliver --limit 100` once |
| `fluctara-mail-deliver.timer` | Triggers the drain every minute |

`setup.sh` installs and enables the timer. The drain is sink-safe: until the
real-send gate is enabled it records deterministic `sink:` deliveries without
touching the network, so the timer can run in production before live mail is
switched on. Permanent provider rejections are dead-lettered (`status=failed`);
transient failures are retried with exponential backoff until the retry budget
is exhausted.

## Daily User Statistics

A oneshot service records one row of aggregate account counts per UTC day in
`app.db`; the public website shows the external count. It reads the auth and
billing stores read-only and prints counts only.

| Unit | Role |
| --- | --- |
| `fluctara-user-statistics.service` | Runs `fluctara ops user-statistics-snapshot` once |
| `fluctara-user-statistics.timer` | Triggers the snapshot daily at 00:15 UTC (`Persistent=true`) |

Both `setup.sh` and `update.sh` write the two units from `deploy/user_statistics_units.sh`
and enable the timer, so an existing host receives them with its next update.

An erasure keeps a minimised proof of each consent decision for three years
(`RET-CONSENT-PROOF`). A second oneshot service deletes the proofs whose period has ended
from the rights journal and prints only the count.

| Unit | Role |
| --- | --- |
| `fluctara-consent-proof-retention.service` | Runs `fluctara ops consent-proof-retention` once |
| `fluctara-consent-proof-retention.timer` | Triggers the sweep daily at 00:45 UTC (`Persistent=true`) |

`setup.sh` and `update.sh` write these units from `deploy/consent_proof_units.sh` and enable
the timer in the same way.
See [Public Statistics API](../docs/manual/api/public-statistics.md).

Inspect or run it manually:

```bash
systemctl status fluctara-mail-deliver.timer
sudo -u fluctara FLUCTARA_MAIL_DB_PATH=/var/lib/fluctara/mail.db \
  /opt/fluctara/app/.venv/bin/fluctara ops mail-deliver --limit 100
```

## Enabling Real Mail Send (gated — requires explicit approval)

Real WebHouse SMTP delivery stays disabled until every gate below is satisfied.
Do **not** flip `FLUCTARA_MAIL_ALLOW_REAL_SEND=true` before the seed-send
evidence exists; the transport refuses to build without a passing readiness
report.

1. **Credentials.** Copy the role-mailbox SMTP credentials from the vault into
   the root-only env file `/etc/fluctara/fluctara.env` (never into the repo):
   `FLUCTARA_SMTP_NO_REPLY_USERNAME`/`_PASSWORD`, and the same for `SECURITY`,
   `SUPPORT`, `BILLING`, `PRIVACY`, `LEGAL`, `UPDATES`, `ALERTS`, `BOUNCES`,
   plus the default `FLUCTARA_SMTP_USERNAME`/`FLUCTARA_SMTP_PASSWORD`.
2. **Controlled seed send.** Send one message from `no-reply@fluctara.com` to a
   monitored inbox and capture the received headers (`Authentication-Results`
   with `dmarc=pass` and `dkim=pass` or `spf=pass`, plus the message ID) into an
   internal evidence file (gitignored, e.g.
   `<private folder>/seed_send_evidence_<date>.md`).
3. **Readiness report.** Generate the deploy gate report:

   ```bash
   FLUCTARA_MAIL_ALLOW_REAL_SEND=true \
   fluctara ops mail-readiness \
     --seed-evidence <private folder>/seed_send_evidence_<date>.md \
     --role-mailbox-inventory <private folder>/role_mailbox_inventory_<date>.json \
     --legal-review <private folder>/legal_compliance_record_<date>.md \
     --require-real-send-ready \
     --output /var/backups/fluctara/evidence/mail-readiness.json --json
   ```

   It must print `real_send_ready=true` and exit 0.
4. **Flip the gate.** Only then set in `/etc/fluctara/fluctara.env`:
   `FLUCTARA_MAIL_TRANSPORT=smtp` and `FLUCTARA_MAIL_ALLOW_REAL_SEND=true`,
   then `systemctl restart fluctara`. The next drain pass delivers through SMTP.

`scripts/enable_real_mail_send.sh` automates steps 3–4 with the same gate checks
but performs **no** live send and refuses to run until the evidence files exist.

## Production Paths

| Concern | Path |
| --- | --- |
| Code (exact release tree, no Git checkout) | `/opt/fluctara/app` |
| Release record | `/opt/fluctara/app/DEPLOYED_SHA` |
| Staged releases (removed after a healthy release) | `/opt/fluctara/releases` |
| Previous release, for `deploy/rollback.sh` | `/opt/fluctara/app-previous` |
| Production CPython, installed by uv | `/opt/fluctara/python` |
| Persistent data | `/var/lib/fluctara` |
| Paid media custody (`FLUCTARA_COMMERCE_ASSET_ROOT`, `root:fluctara` `0750`) | `/srv/fluctara-paid-media` |
| Backups | `/var/backups/fluctara` |
| Logs | `/var/log/fluctara` |
| Secrets | `/etc/fluctara/fluctara.env` |
