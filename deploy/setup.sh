#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Production setup script
# Fluctara Production Setup — Hetzner CX22 (Ubuntu 24.04)
# Run as root: bash setup.sh
set -euo pipefail

echo "=== Fluctara Production Setup ==="
# shellcheck disable=SC2016  # $PATH must expand in the target shell, not here
RUST_PATH='export PATH="/home/fluctara/.cargo/bin:/root/.cargo/bin:$PATH";'
APP_DIR="${FLUCTARA_APP_DIR:-/opt/fluctara/app}"
DATA_DIR="${FLUCTARA_DATA_DIR:-/var/lib/fluctara}"
BACKUP_DIR="${FLUCTARA_BACKUP_DIR:-/var/backups/fluctara}"
LOG_DIR="${FLUCTARA_LOG_DIR:-/var/log/fluctara}"
CONFIG_DIR="${FLUCTARA_CONFIG_DIR:-/etc/fluctara}"
ENV_FILE="${CONFIG_DIR}/fluctara.env"

# 1. System packages
apt-get update
apt-get install -y \
    python3.12 python3.12-venv python3.12-dev \
    nginx certbot python3-certbot-nginx \
    git build-essential pkg-config libssl-dev \
    curl

# 2. Install Rust
if ! command -v rustup &>/dev/null; then
    curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y
    # shellcheck disable=SC1091  # created by rustup at runtime
    source "$HOME/.cargo/env"
fi

# 3. Create fluctara user
if ! id -u fluctara &>/dev/null; then
    useradd -r -m -s /bin/bash fluctara
fi

# 4. Clone repo
mkdir -p "$(dirname "${APP_DIR}")"
if [ ! -d "${APP_DIR}" ]; then
    git clone https://github.com/anulum/fluctara.git "${APP_DIR}"
    chown -R fluctara:fluctara "${APP_DIR}"
fi

cd "${APP_DIR}"

# 5. Python venv + deps
sudo -u fluctara python3.12 -m venv .venv
sudo -u fluctara .venv/bin/pip install --upgrade pip
sudo -u fluctara .venv/bin/pip install -e ".[all]"
sudo -u fluctara .venv/bin/pip install maturin

# 6. Build Rust extension
cd fluctara-rs
sudo -u fluctara bash -c "${RUST_PATH} source '${APP_DIR}/.venv/bin/activate' && maturin develop --release -m crates/fluctara-python/Cargo.toml"
cd "${APP_DIR}"

# 7. Persistent directories outside the code path
mkdir -p "${DATA_DIR}" "${BACKUP_DIR}" "${LOG_DIR}" "${CONFIG_DIR}"
chown fluctara:fluctara "${DATA_DIR}" "${BACKUP_DIR}" "${LOG_DIR}"
chmod 700 "${DATA_DIR}" "${BACKUP_DIR}" "${CONFIG_DIR}"
chmod 750 "${LOG_DIR}"

# 8. Environment file
if [ ! -f "${ENV_FILE}" ]; then
    GENERATED_AUTH_SECRET="$(openssl rand -hex 32)"
    GENERATED_PRIVACY_HMAC_KEY="$(openssl rand -hex 32)"
    cat > "${ENV_FILE}" <<ENVEOF
FLUCTARA_AUTH_SECRET=${GENERATED_AUTH_SECRET}
FLUCTARA_PRIVACY_HMAC_KEY=${GENERATED_PRIVACY_HMAC_KEY}
# Ed25519 rollout: add FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY and
# FLUCTARA_TOKEN_SIGNING_KID after generating a protected key seed. Keep this
# true until every legacy token has exceeded its maximum lifetime.
FLUCTARA_TOKEN_ACCEPT_LEGACY_HMAC=true
FLUCTARA_PRODUCTION=true
FLUCTARA_DB_PATH=${DATA_DIR}/app.db
FLUCTARA_DB_URL=sqlite:///${DATA_DIR}/app.db
FLUCTARA_AUTH_DB_PATH=${DATA_DIR}/auth.db
FLUCTARA_BILLING_DB_PATH=${DATA_DIR}/billing.db
FLUCTARA_MAIL_DB_PATH=${DATA_DIR}/mail.db
FLUCTARA_RIGHTS_DB_PATH=${DATA_DIR}/rights.db
FLUCTARA_DELIVERY_DB_PATH=${DATA_DIR}/delivery.db
FLUCTARA_EVIDENCE_GRAPH_DB_PATH=${DATA_DIR}/evidence-graph.db
FLUCTARA_CLAIM_LIFECYCLE_DB_PATH=${DATA_DIR}/claim-lifecycle.db
FLUCTARA_MAIL_TRANSPORT=sink
FLUCTARA_MAIL_ALLOW_REAL_SEND=false
FLUCTARA_IMAP_ALLOW_REAL_POLL=false
FLUCTARA_MAIL_READINESS_REPORT_PATH=${BACKUP_DIR}/evidence/mail-readiness.json
FLUCTARA_LOG_LEVEL=INFO
FLUCTARA_HOST=127.0.0.1
FLUCTARA_PORT=8000
ENVEOF
    chown root:fluctara "${ENV_FILE}"
    chmod 640 "${ENV_FILE}"
    unset GENERATED_AUTH_SECRET GENERATED_PRIVACY_HMAC_KEY
    echo "Generated distinct auth and privacy HMAC secrets in ${ENV_FILE}."
    echo "!!! IMPORTANT: add the protected Ed25519 token key before closing the legacy-token window !!!"
fi

# 8b. Materialize lazy evidence authorities so the first backup includes them
sudo -u fluctara python3.12 -c \
    "import sqlite3; [sqlite3.connect(path).close() for path in ('${DATA_DIR}/delivery.db', '${DATA_DIR}/evidence-graph.db', '${DATA_DIR}/claim-lifecycle.db')]"

# 9. Database migrations
sudo -u fluctara bash -c "source '${APP_DIR}/.venv/bin/activate' && cd '${APP_DIR}' && set -a && source '${ENV_FILE}' && set +a && alembic upgrade head"

# 10. Systemd service
cat > /etc/systemd/system/fluctara.service <<SVCEOF
[Unit]
Description=Fluctara Engine
After=network.target

[Service]
Type=exec
User=fluctara
Group=fluctara
WorkingDirectory=${APP_DIR}
EnvironmentFile=${ENV_FILE}
ExecStart=${APP_DIR}/.venv/bin/uvicorn fluctara.server:create_app --factory --host 127.0.0.1 --port 8000
Restart=always
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadOnlyPaths=${APP_DIR}
ReadWritePaths=${DATA_DIR} ${LOG_DIR} ${BACKUP_DIR}

[Install]
WantedBy=multi-user.target
SVCEOF

systemctl daemon-reload
systemctl enable fluctara
systemctl start fluctara

# 10b. Mail outbox drain (oneshot service + minute timer)
# The API server only enqueues durable outbox rows; this drains them through the
# gated transport. It stays sink-safe until the real-send gate is enabled, so it
# can run in production before live mail is switched on.
cat > /etc/systemd/system/fluctara-mail-deliver.service <<MAILSVCEOF
[Unit]
Description=Fluctara mail outbox drain
After=network.target fluctara.service

[Service]
Type=oneshot
User=fluctara
Group=fluctara
WorkingDirectory=${APP_DIR}
EnvironmentFile=${ENV_FILE}
ExecStart=${APP_DIR}/.venv/bin/fluctara ops mail-deliver --limit 100
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadOnlyPaths=${APP_DIR}
ReadWritePaths=${DATA_DIR} ${LOG_DIR}
MAILSVCEOF

cat > /etc/systemd/system/fluctara-mail-deliver.timer <<MAILTIMEREOF
[Unit]
Description=Drain the Fluctara mail outbox every minute

[Timer]
OnBootSec=2min
OnUnitActiveSec=1min
AccuracySec=15s
Persistent=true

[Install]
WantedBy=timers.target
MAILTIMEREOF

systemctl daemon-reload
systemctl enable fluctara-mail-deliver.timer
systemctl start fluctara-mail-deliver.timer

# 11. Nginx reverse proxy
cat > /etc/nginx/sites-available/fluctara <<'NGXEOF'
server {
    listen 80;
    server_name api.fluctara.com;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location /ws/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_read_timeout 86400;
    }
}
NGXEOF

ln -sf /etc/nginx/sites-available/fluctara /etc/nginx/sites-enabled/
rm -f /etc/nginx/sites-enabled/default
nginx -t && systemctl reload nginx

# 12. Firewall
ufw allow 22/tcp
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable

echo ""
echo "=== Setup Complete ==="
echo ""
echo "Next steps:"
echo "  1. Add the protected Ed25519 token key to ${ENV_FILE}"
echo "  2. Run: systemctl restart fluctara"
echo "  3. Point DNS: api.fluctara.com → $(curl -s ifconfig.me)"
echo "  4. Run: certbot --nginx -d api.fluctara.com"
echo "  5. Test: curl https://api.fluctara.com/health"
echo ""
