<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Deployment guide
-->

# Fluctara Deployment — Hetzner CX22

## Step 1: Order Server

1. Go to https://console.hetzner.cloud
2. Create project "Fluctara"
3. Add Server:
   - Location: **Helsinki** (closest to CH, GDPR-compliant)
   - Image: **Ubuntu 24.04**
   - Type: **CX22** (2 vCPU, 4 GB RAM, 40 GB SSD) — €4.35/month
   - SSH Key: add your public key
   - Name: `fluctara-prod`
4. Note the IP address

## Step 2: DNS

Add these records at your registrar:

```
app.fluctara.com    A    <server-ip>
api.fluctara.com    A    <server-ip>
```

`app.fluctara.com` serves the app and proxies `/api/` and `/ws/` to the same
backend process (`fluctara-app/operations/nginx/app.fluctara.com.conf`), so the
app, its API and the customer-facing purchase routes share one origin. The
`api.fluctara.com` host stays while providers still call the URLs registered on
it; customer-facing defaults (access links, download tickets, the checkout
confirmation) follow `FLUCTARA_APP_BASE_URL` and therefore the app host.

## Step 3: Run Setup Script

```bash
ssh root@<server-ip>
curl -sSL https://raw.githubusercontent.com/anulum/fluctara/main/deploy/setup.sh | bash
```

Or manually copy `deploy/setup.sh` and run it.

## Step 4: Verify Secrets and Configure Token Signing

``setup.sh`` generates distinct 32-byte random auth and privacy-HMAC secrets
directly into the root-owned environment file. Verify the file mode and add the
protected Ed25519 signing seed and key ID described in the configuration guide;
never reuse either generated HMAC secret as the Ed25519 seed. Delivery-receipt
integrity uses a domain-separated key derived from the privacy HMAC key.

```bash
ssh root@<server-ip>
stat -c '%U:%G %a %n' /etc/fluctara/fluctara.env
# Expected: root:fluctara 640 /etc/fluctara/fluctara.env
# Add FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY and FLUCTARA_TOKEN_SIGNING_KID.
systemctl restart fluctara
```

## Step 5: TLS Certificate

```bash
ssh root@<server-ip>
certbot --nginx -d api.fluctara.com
```

## Step 6: Deploy Frontend

Locally:
```bash
cd fluctara.com
npm run build
# FTP upload build/ contents to shared hosting → fluctara.com
```

## Updating

First bind the selected backend SHA to a successful hosted CI run and confirm
that the private remote `main` points to that same SHA. Record the run ID and
conclusion in the release receipt. The updater checks source identity, not CI.
Do not invoke it while release scope, backups, migration rehearsal or operator
authority are unresolved.

For the **first** release containing the exact-source guard, the on-server
checkout still has the old updater, which pulls an unselected tip. Do not run
that copy. From the canonical local backend repository, stream the updater
stored in the selected committed object over the authorised SSH connection:

```bash
set -euo pipefail
release_sha='REPLACE_WITH_FULL_40_CHARACTER_GREEN_CI_SHA'
deploy_host='root@REPLACE_WITH_APPROVED_SERVER'
[[ "${release_sha}" =~ ^[0-9a-f]{40}$ ]]
git cat-file -e "${release_sha}^{commit}"
remote_sha="$(git ls-remote --exit-code origin refs/heads/main | awk '{print $1}')"
[[ "${remote_sha}" == "${release_sha}" ]]
git show "${release_sha}:deploy/update.sh" |
  ssh -T "${deploy_host}" "FLUCTARA_RELEASE_SHA=${release_sha} bash -s"
```

This reads source only from the selected Git object; untracked workstation
files cannot alter the transmitted script. The script checks the production
checkout and fetched remote tip before creating backups, then advances only to
that SHA. A changed remote tip or dirty production checkout aborts rather than
selecting another commit. Preserve the full command result and actual deployed
SHA in the private release receipt. This command is an operator procedure,
not permission to connect or deploy now.

Once the guarded updater is present in the production checkout, later releases
may use that checked-in copy:

```bash
ssh root@REPLACE_WITH_APPROVED_SERVER
FLUCTARA_RELEASE_SHA='REPLACE_WITH_FULL_40_CHARACTER_GREEN_CI_SHA' bash /opt/fluctara/deploy/update.sh
```

The script is layout-robust: `FLUCTARA_APP_DIR` (default `/opt/fluctara/app`)
holds the venv and runtime databases, while the git checkout is derived from it
at runtime — it may be the same directory (as `setup.sh` provisions) or an
ancestor (the current prod box keeps the checkout at `/opt/fluctara` with the
venv in `/opt/fluctara/app`). Run the copy inside the git checkout; a stale
copy under a non-checkout directory will not receive fixes. Set the full
40-character lowercase commit SHA whose exact hosted CI run is green; the
script does not verify CI itself. It requires a clean `main` checkout, fetches
`origin/main`, refuses a different tip or non-fast-forward, and deploys only
the selected object. Ignore runtime-only files in the local checkout's
`.git/info/exclude` if needed; do not hide unreviewed source changes.

The update creates a pre-deploy SQLite backup under
`/var/backups/fluctara/predeploy/`, fast-forwards to the selected SHA and reinstalls
the app into the venv, rebuilds the Rust extension only when `fluctara-rs/`
changed, rehearses Alembic migration against restored staging copies under
`/var/backups/fluctara/staging/` and runs the live migration only when the
migration tree changed (`FLUCTARA_FORCE_RUST=1` / `FLUCTARA_FORCE_MIGRATE=1`
override the skips), dry-imports the app **before** touching the service, then
restarts and polls `/health` through the ~40 s cold start.

The protected database set includes `app.db` (the SQLAlchemy ORM and commerce
tables), `delivery.db` (the append-only DeliveryReceipt authority),
`evidence-graph.db` (the pseudonymous immutable intervention evidence history),
and `claim-lifecycle.db` (the append-only accountable claim-review authority).
Restore rehearsals keep all four aligned with the auth, billing, mail and rights
databases.

Before the first update that contains these authorities, existing installations
must add `FLUCTARA_DELIVERY_DB_PATH=/var/lib/fluctara/delivery.db` and
`FLUCTARA_EVIDENCE_GRAPH_DB_PATH=/var/lib/fluctara/evidence-graph.db`, plus
`FLUCTARA_CLAIM_LIFECYCLE_DB_PATH=/var/lib/fluctara/claim-lifecycle.db` (or
their equivalent protected data paths), to `/etc/fluctara/fluctara.env`. The
update fails closed when any is absent and materializes empty SQLite authority
files before the first eight-database backup.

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
   `docs/internal/seed_send_evidence_<date>.md`).
3. **Readiness report.** Generate the deploy gate report:
   ```bash
   FLUCTARA_MAIL_ALLOW_REAL_SEND=true \
   fluctara ops mail-readiness \
     --seed-evidence docs/internal/seed_send_evidence_<date>.md \
     --role-mailbox-inventory docs/internal/role_mailbox_inventory_<date>.json \
     --legal-review docs/internal/legal_compliance_record_<date>.md \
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
| Code | `/opt/fluctara/app` |
| Persistent data | `/var/lib/fluctara` |
| Backups | `/var/backups/fluctara` |
| Logs | `/var/log/fluctara` |
| Secrets | `/etc/fluctara/fluctara.env` |
