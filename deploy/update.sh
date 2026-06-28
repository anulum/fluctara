#!/usr/bin/env bash
# Fluctara Production Update — backup, rehearse migration, pull, build, migrate, restart
# Run as root: bash update.sh
set -euo pipefail

echo "=== Fluctara Update ==="

APP_DIR="${FLUCTARA_APP_DIR:-/opt/fluctara/app}"
ENV_FILE="${FLUCTARA_ENV_FILE:-/etc/fluctara/fluctara.env}"
BACKUP_BASE="${FLUCTARA_BACKUP_BASE:-/var/backups/fluctara}"
STAGING_BASE="${FLUCTARA_STAGING_BASE:-/var/backups/fluctara/staging}"
RUST_PATH='export PATH="/home/fluctara/.cargo/bin:/root/.cargo/bin:$PATH";'

cd "${APP_DIR}"
set -a
source "${ENV_FILE}"
set +a

APP_DB="${FLUCTARA_DB_PATH:?FLUCTARA_DB_PATH must be set}"
AUTH_DB="${FLUCTARA_AUTH_DB_PATH:?FLUCTARA_AUTH_DB_PATH must be set}"
BILLING_DB="${FLUCTARA_BILLING_DB_PATH:?FLUCTARA_BILLING_DB_PATH must be set}"
MAIL_DB="${FLUCTARA_MAIL_DB_PATH:?FLUCTARA_MAIL_DB_PATH must be set}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
PREDEPLOY_BACKUP="${BACKUP_BASE}/predeploy/${STAMP}"
GATE_BACKUP="${BACKUP_BASE}/premigration/${STAMP}"
GATE_STAGING="${STAGING_BASE}/${STAMP}"

# Backup before code changes touch the checkout.
sudo -u fluctara bash -c "source '${APP_DIR}/.venv/bin/activate' && fluctara ops sqlite-backup \
  --reason predeploy \
  --backup-root '${PREDEPLOY_BACKUP}' \
  --database auth='${AUTH_DB}' \
  --database billing='${BILLING_DB}' \
  --database mail='${MAIL_DB}' \
  --database app='${APP_DB}'"

# Pull latest
sudo -u fluctara git pull

# Update Python deps
sudo -u fluctara .venv/bin/pip install -e ".[all]" --quiet

# Rebuild Rust extension
cd fluctara-rs
sudo -u fluctara bash -c "${RUST_PATH} source '${APP_DIR}/.venv/bin/activate' && maturin develop --release -m crates/fluctara-python/Cargo.toml"
cd "${APP_DIR}"

# Rehearse migrations on restored staging copies before live migration.
sudo -u fluctara bash -c "source '${APP_DIR}/.venv/bin/activate' && set -a && source '${ENV_FILE}' && set +a && fluctara ops sqlite-safety-gate \
  --reason premigration \
  --backup-root '${GATE_BACKUP}' \
  --staging-root '${GATE_STAGING}' \
  --database auth='${AUTH_DB}' \
  --database billing='${BILLING_DB}' \
  --database mail='${MAIL_DB}' \
  --database app='${APP_DB}' \
  --migration-command 'alembic upgrade head' \
  --smoke-command 'python validation/scripts/smoke_test.py'"

# Run migrations
sudo -u fluctara bash -c "source '${APP_DIR}/.venv/bin/activate' && cd '${APP_DIR}' && set -a && source '${ENV_FILE}' && set +a && alembic upgrade head"

# Restart
systemctl restart fluctara

echo "=== Update Complete ==="
echo "Status: $(systemctl is-active fluctara)"
curl -s http://127.0.0.1:8000/health | python3 -m json.tool
