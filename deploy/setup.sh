#!/usr/bin/env bash
# Fluctara Production Setup — Hetzner CX22 (Ubuntu 24.04)
# Run as root: bash setup.sh
set -euo pipefail

echo "=== Fluctara Production Setup ==="
RUST_PATH='export PATH="/home/fluctara/.cargo/bin:/root/.cargo/bin:$PATH";'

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
    source "$HOME/.cargo/env"
fi

# 3. Create fluctara user
if ! id -u fluctara &>/dev/null; then
    useradd -r -m -s /bin/bash fluctara
fi

# 4. Clone repo
if [ ! -d /opt/fluctara ]; then
    git clone https://github.com/anulum/fluctara.git /opt/fluctara
    chown -R fluctara:fluctara /opt/fluctara
fi

cd /opt/fluctara

# 5. Python venv + deps
sudo -u fluctara python3.12 -m venv .venv
sudo -u fluctara .venv/bin/pip install --upgrade pip
sudo -u fluctara .venv/bin/pip install -e ".[all]"
sudo -u fluctara .venv/bin/pip install maturin

# 6. Build Rust extension
cd fluctara-rs
sudo -u fluctara bash -c "${RUST_PATH} source /opt/fluctara/.venv/bin/activate && maturin develop --release -m crates/fluctara-python/Cargo.toml"
cd /opt/fluctara

# 7. Data directory
mkdir -p /opt/fluctara/data
chown fluctara:fluctara /opt/fluctara/data

# 8. Environment file
if [ ! -f /opt/fluctara/.env ]; then
    cat > /opt/fluctara/.env <<'ENVEOF'
FLUCTARA_AUTH_SECRET=CHANGE_ME_GENERATE_WITH_openssl_rand_hex_32
FLUCTARA_DB_PATH=/opt/fluctara/data/fluctara.db
FLUCTARA_LOG_LEVEL=INFO
FLUCTARA_HOST=127.0.0.1
FLUCTARA_PORT=8000
ENVEOF
    chown fluctara:fluctara /opt/fluctara/.env
    chmod 600 /opt/fluctara/.env
    echo "!!! IMPORTANT: Edit /opt/fluctara/.env and set FLUCTARA_AUTH_SECRET !!!"
fi

# 9. Database migrations
sudo -u fluctara bash -c "source /opt/fluctara/.venv/bin/activate && cd /opt/fluctara && set -a && source .env && set +a && alembic upgrade head"

# 10. Systemd service
cat > /etc/systemd/system/fluctara.service <<'SVCEOF'
[Unit]
Description=Fluctara Engine
After=network.target

[Service]
Type=exec
User=fluctara
Group=fluctara
WorkingDirectory=/opt/fluctara
EnvironmentFile=/opt/fluctara/.env
ExecStart=/opt/fluctara/.venv/bin/uvicorn fluctara.server:create_app --factory --host 127.0.0.1 --port 8000
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
SVCEOF

systemctl daemon-reload
systemctl enable fluctara
systemctl start fluctara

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
echo "  1. Edit /opt/fluctara/.env — set FLUCTARA_AUTH_SECRET"
echo "  2. Run: systemctl restart fluctara"
echo "  3. Point DNS: api.fluctara.com → $(curl -s ifconfig.me)"
echo "  4. Run: certbot --nginx -d api.fluctara.com"
echo "  5. Test: curl https://api.fluctara.com/health"
echo ""
