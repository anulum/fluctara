#!/usr/bin/env bash
# Fluctara Production Update — pull, build, migrate, restart
# Run as root: bash update.sh
set -euo pipefail

echo "=== Fluctara Update ==="

cd /opt/fluctara
RUST_PATH='export PATH="/home/fluctara/.cargo/bin:/root/.cargo/bin:$PATH";'

# Pull latest
sudo -u fluctara git pull

# Update Python deps
sudo -u fluctara .venv/bin/pip install -e ".[all]" --quiet

# Rebuild Rust extension
cd fluctara-rs
sudo -u fluctara bash -c "${RUST_PATH} source /opt/fluctara/.venv/bin/activate && maturin develop --release -m crates/fluctara-python/Cargo.toml"
cd /opt/fluctara

# Run migrations
sudo -u fluctara bash -c "source /opt/fluctara/.venv/bin/activate && cd /opt/fluctara && set -a && source .env && set +a && alembic upgrade head"

# Restart
systemctl restart fluctara

echo "=== Update Complete ==="
echo "Status: $(systemctl is-active fluctara)"
curl -s http://127.0.0.1:8000/health | python3 -m json.tool
