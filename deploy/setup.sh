#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Production setup script
# Fluctara Production Setup — FLUCTARA's part of the shared production host (Ubuntu 24.04).
# The host baseline (TLS proxy, firewall, SSH, host backups) belongs to the host operator; this script
# installs only FLUCTARA: its user, Rust toolchain, application tree, venv, native extension, data
# directories, environment template and systemd units. First provisioning only; later releases go
# through deploy/release.sh. Stage the tree first (FLUCTARA_STAGE_ONLY=1 deploy/release.sh), then on the
# host, as root:
#   FLUCTARA_RELEASE_SHA=<sha> FLUCTARA_STAGED_TREE=/opt/fluctara/releases/<sha> \
#     bash /opt/fluctara/releases/<sha>/deploy/setup.sh
set -euo pipefail

# The production interpreter: the floor in pyproject.toml, at the patch level CI runs.
# uv installs it from the hash-locked deploy/requirements-uv.txt; Ubuntu 24.04 ships no
# python3.14, and uv checks every interpreter download against its published digest.
PRODUCTION_PYTHON="3.14.10"
# The Rust installer. The digest is the one published beside the archive of this version;
# to use another version, set both.
RUSTUP_VERSION="${FLUCTARA_RUSTUP_VERSION:-1.29.4}"
RUSTUP_SHA256="${FLUCTARA_RUSTUP_SHA256:-dd881cd289f588cae10e098b675fe77e2dc66cba7246a2ef2381f33a0f363c13}"
RUNTIME_EXCLUDES=(
  --exclude=/.venv/
  --exclude=/fluctara-rs/target/
  --exclude=/DEPLOYED_SHA
  --exclude=__pycache__/
  --exclude=*.egg-info/
)

main() {
  echo "=== Fluctara Production Setup ==="

  local release_sha="${FLUCTARA_RELEASE_SHA:-}"
  if [[ ! "${release_sha}" =~ ^[0-9a-f]{40}$ ]]; then
    echo "ABORT: FLUCTARA_RELEASE_SHA must be a full lowercase 40-character commit SHA." >&2
    return 1
  fi
  local staged="${FLUCTARA_STAGED_TREE:-}"
  staged="${staged%/}"
  if [[ -z "${staged}" || ! -d "${staged}" || "$(basename "${staged}")" != "${release_sha}" ]]; then
    echo "ABORT: FLUCTARA_STAGED_TREE must be the staged release directory named after the SHA." >&2
    return 1
  fi
  if [[ ! -f "${staged}.sha256" ]] \
      || ! (cd "${staged}" && find . -type f -print0 | sort -z | xargs -0 -r sha256sum) \
        | cmp -s - "${staged}.sha256"; then
    echo "ABORT: the staged release tree differs from its manifest." >&2
    return 1
  fi

  APP_USER="${FLUCTARA_APP_USER:-fluctara}"
  APP_HOME="${FLUCTARA_APP_HOME:-/home/${APP_USER}}"
  local app_home="${APP_HOME}"
  local app_dir="${FLUCTARA_APP_DIR:-/opt/fluctara/app}"
  local data_dir="${FLUCTARA_DATA_DIR:-/var/lib/fluctara}"
  local backup_dir="${FLUCTARA_BACKUP_DIR:-/var/backups/fluctara}"
  local log_dir="${FLUCTARA_LOG_DIR:-/var/log/fluctara}"
  local config_dir="${FLUCTARA_CONFIG_DIR:-/etc/fluctara}"
  local systemd_dir="${FLUCTARA_SYSTEMD_DIR:-/etc/systemd/system}"
  local env_file="${config_dir}/fluctara.env"
  local build_jobs="${FLUCTARA_CARGO_BUILD_JOBS:-2}"
  local rust_path="export PATH=\"${app_home}/.cargo/bin:\$PATH\";"

  if [[ -e "${app_dir}/DEPLOYED_SHA" ]]; then
    echo "ABORT: ${app_dir} is already provisioned; release with deploy/release.sh instead." >&2
    return 1
  fi

  echo "==> System packages"
  apt-get update
  apt-get install -y \
    python3 python3-venv \
    build-essential pkg-config libssl-dev \
    curl rsync

  echo "==> Service user ${APP_USER}"
  if ! id -u "${APP_USER}" &>/dev/null; then
    useradd -r -m -d "${app_home}" -s /bin/bash "${APP_USER}"
  fi

  echo "==> Rust toolchain for ${APP_USER}"
  if [[ ! -x "${app_home}/.cargo/bin/cargo" ]]; then
    install_rustup
  fi

  echo "==> Application tree ${release_sha:0:12}"
  install -d -o "${APP_USER}" -g "${APP_USER}" -m 0755 "${app_dir}"
  run_as_app rsync -a --delete "${RUNTIME_EXCLUDES[@]}" "${staged}/" "${app_dir}/"

  echo "==> CPython ${PRODUCTION_PYTHON} for ${APP_USER}"
  local uv_env="${app_home}/.local/share/fluctara-uv"
  local python_dir="${app_home}/.local/share/uv/python"
  if [[ ! -x "${uv_env}/bin/uv" ]]; then
    run_as_app python3 -m venv "${uv_env}"
    run_as_app "${uv_env}/bin/pip" install --require-hashes -r "${app_dir}/deploy/requirements-uv.txt"
  fi
  run_as_app env UV_PYTHON_INSTALL_DIR="${python_dir}" "${uv_env}/bin/uv" python install "${PRODUCTION_PYTHON}"

  echo "==> Python environment and native extension"
  run_as_app env UV_PYTHON_INSTALL_DIR="${python_dir}" "${uv_env}/bin/uv" venv --seed \
    --python "${PRODUCTION_PYTHON}" "${app_dir}/.venv"
  run_as_app "${app_dir}/.venv/bin/pip" install --upgrade pip
  # The hash-pinned runtime set the runtime SBOM describes, the project without
  # resolving anything anew, and the pinned extension builder.
  run_as_app bash -c "cd '${app_dir}' \
    && '${app_dir}/.venv/bin/pip' install --require-hashes -r docs/trust/sbom/requirements-runtime-py3.14.txt \
    && '${app_dir}/.venv/bin/pip' install --no-deps -e . \
    && '${app_dir}/.venv/bin/pip' install maturin==1.16.0"
  run_as_app bash -c "${rust_path} cd '${app_dir}/fluctara-rs' \
    && source '${app_dir}/.venv/bin/activate' \
    && CARGO_BUILD_JOBS='${build_jobs}' nice -n 15 maturin develop --release -m crates/fluctara-python/Cargo.toml"

  echo "==> Data, backup, log and configuration directories"
  mkdir -p "${data_dir}" "${backup_dir}" "${log_dir}" "${config_dir}"
  chown "${APP_USER}:${APP_USER}" "${data_dir}" "${backup_dir}" "${log_dir}"
  chmod 700 "${data_dir}" "${backup_dir}" "${config_dir}"
  chmod 750 "${log_dir}"

  if [[ ! -f "${env_file}" ]]; then
    echo "==> Environment file ${env_file}"
    write_env_template "${env_file}" "${data_dir}" "${backup_dir}"
  fi

  # The loader comes from the release tree verified above.
  # shellcheck source=deploy/env_file.sh
  source "${staged}/deploy/env_file.sh"
  # shellcheck source=deploy/user_statistics_units.sh
  source "${staged}/deploy/user_statistics_units.sh"
  # shellcheck source=deploy/consent_proof_units.sh
  source "${staged}/deploy/consent_proof_units.sh"
  load_systemd_env_file "${env_file}"

  echo "==> Databases"
  # Evidence and claim authorities are lazy; materialize them so the first backup has the full set.
  run_as_app "${app_dir}/.venv/bin/python" -c \
    'import sqlite3, sys; [sqlite3.connect(path).close() for path in sys.argv[1:]]' \
    "${FLUCTARA_DELIVERY_DB_PATH:?}" "${FLUCTARA_EVIDENCE_GRAPH_DB_PATH:?}" \
    "${FLUCTARA_CLAIM_LIFECYCLE_DB_PATH:?}"
  run_as_app bash -c "cd '${app_dir}' && '${app_dir}/.venv/bin/alembic' upgrade head"

  echo "==> systemd units"
  write_units "${systemd_dir}" "${app_dir}" "${env_file}" "${data_dir}" "${log_dir}" "${backup_dir}"
  write_user_statistics_units "${systemd_dir}" "${app_dir}" "${env_file}" "${data_dir}"
  write_consent_proof_units "${systemd_dir}" "${app_dir}" "${env_file}" "${data_dir}"
  printf '%s\n' "${release_sha}" | run_as_app tee "${app_dir}/DEPLOYED_SHA" >/dev/null
  systemctl daemon-reload
  systemctl enable --now fluctara.service
  systemctl enable --now fluctara-mail-deliver.timer
  systemctl enable --now fluctara-user-statistics.timer
  systemctl enable --now fluctara-consent-proof-retention.timer

  echo ""
  echo "=== Setup Complete: ${release_sha} ==="
  echo "Next steps (deploy/README.md):"
  echo "  1. Add the protected Ed25519 token key and the vault values to ${env_file}, then restart fluctara."
  echo "  2. Host operator: install the FLUCTARA site from the frontend repository"
  echo "     (operations/caddy/fluctara.caddy) and point app.fluctara.com and api.fluctara.com here."
  echo "  3. Check: curl -fsS http://127.0.0.1:8000/ready"
}

# Write the first environment file: generated secrets, data paths, passkey domain and safe mail defaults.
#
# Arguments:
#   $1  environment file path
#   $2  data directory
#   $3  backup directory
write_env_template() (
  local auth_secret privacy_key phi_key pending_env
  auth_secret="$(openssl rand -hex 32)"
  privacy_key="$(openssl rand -hex 32)"
  phi_key="$(openssl rand -hex 32)"
  pending_env="$(mktemp -- "$1.XXXXXX")"
  trap 'rm -f -- "${pending_env}"' EXIT
  cat > "${pending_env}" <<ENVEOF
FLUCTARA_AUTH_SECRET=${auth_secret}
FLUCTARA_PRIVACY_HMAC_KEY=${privacy_key}
FLUCTARA_PHI_ENCRYPTION_KEY=${phi_key}
# Ed25519 rollout: add FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY and
# FLUCTARA_TOKEN_SIGNING_KID after generating a protected key seed. Keep this
# true until every legacy token has exceeded its maximum lifetime.
FLUCTARA_TOKEN_ACCEPT_LEGACY_HMAC=true
FLUCTARA_PRODUCTION=true
FLUCTARA_DB_PATH=$2/app.db
FLUCTARA_DB_URL=sqlite:///$2/app.db
FLUCTARA_AUTH_DB_PATH=$2/auth.db
FLUCTARA_BILLING_DB_PATH=$2/billing.db
FLUCTARA_MAIL_DB_PATH=$2/mail.db
FLUCTARA_RIGHTS_DB_PATH=$2/rights.db
FLUCTARA_DELIVERY_DB_PATH=$2/delivery.db
FLUCTARA_EVIDENCE_GRAPH_DB_PATH=$2/evidence-graph.db
FLUCTARA_CLAIM_LIFECYCLE_DB_PATH=$2/claim-lifecycle.db
# Passkeys belong to this domain. A later change makes every registered passkey unusable.
FLUCTARA_WEBAUTHN_RP_ID=app.fluctara.com
FLUCTARA_WEBAUTHN_ORIGIN=https://app.fluctara.com
FLUCTARA_MAIL_TRANSPORT=sink
FLUCTARA_MAIL_ALLOW_REAL_SEND=false
FLUCTARA_IMAP_ALLOW_REAL_POLL=false
FLUCTARA_MAIL_READINESS_REPORT_PATH=$3/evidence/mail-readiness.json
FLUCTARA_LOG_LEVEL=INFO
FLUCTARA_HOST=127.0.0.1
FLUCTARA_PORT=8000
# Permanent access, values from the vault section "FLUCTARA Granted Access" (never in the repository):
# FLUCTARA_BILLING_GRANTED_ACCESS='{"<address>": {"tier": "ENTERPRISE", "reason": "<reason>"}}'
# Operator role, by account id, once those accounts exist and are verified:
# FLUCTARA_OPERATOR_USERS=<account id>[,<account id>...]
# Local paid-media custody directory (digest-addressed immutable files, root:fluctara 0750):
# FLUCTARA_COMMERCE_ASSET_ROOT=/srv/fluctara-paid-media
ENVEOF
  chown "root:${APP_USER}" "${pending_env}"
  chmod 600 "${pending_env}"
  # Publish the completed file without replacing an existing operator configuration.
  ln -T -- "${pending_env}" "$1"
)

# Write the API service and the mail outbox drain (service + one-minute timer).
#
# The API unit is read-only on the code path, writes only data, log and backup
# paths, and carries the resource limits the shared host gives FLUCTARA.
#
# Arguments:
#   $1  systemd unit directory
#   $2  application directory
#   $3  environment file
#   $4  data directory
#   $5  log directory
#   $6  backup directory
write_units() {
  cat > "$1/fluctara.service" <<SVCEOF
[Unit]
Description=Fluctara Engine (API + WebSocket)
After=network-online.target
Wants=network-online.target

[Service]
Type=exec
User=${APP_USER}
Group=${APP_USER}
WorkingDirectory=$2
EnvironmentFile=$3
ExecStart=$2/.venv/bin/uvicorn fluctara.server:create_app --factory --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips=127.0.0.1
Restart=always
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadOnlyPaths=$2
ReadWritePaths=$4 $5 $6
MemoryHigh=2600M
MemoryMax=3G
CPUQuota=300%
CPUWeight=80
IOWeight=60

[Install]
WantedBy=multi-user.target
SVCEOF

  cat > "$1/fluctara-mail-deliver.service" <<MAILSVCEOF
[Unit]
Description=Fluctara mail outbox drain
After=network.target fluctara.service

[Service]
Type=oneshot
User=${APP_USER}
Group=${APP_USER}
WorkingDirectory=$2
EnvironmentFile=$3
ExecStart=$2/.venv/bin/fluctara ops mail-deliver --limit 100
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadOnlyPaths=$2
ReadWritePaths=$4 $5
MAILSVCEOF

  cat > "$1/fluctara-mail-deliver.timer" <<MAILTIMEREOF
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
}

# Install Rust for the app user. The installer runs only when its digest is the pinned one.
install_rustup() {
  local url="https://static.rust-lang.org/rustup/archive/${RUSTUP_VERSION}/x86_64-unknown-linux-gnu/rustup-init"
  # shellcheck disable=SC2016  # the inner shell expands its own variables
  run_as_app sh -c '
    set -eu
    dir="$(mktemp -d)"
    trap "rm -rf -- \"${dir:?}\"" EXIT
    curl --proto "=https" --tlsv1.2 -fsS -o "${dir}/rustup-init" "$1"
    printf "%s  %s\n" "$2" "${dir}/rustup-init" | sha256sum --check --quiet
    chmod +x "${dir}/rustup-init"
    "${dir}/rustup-init" -y --profile minimal
  ' install-rustup "${url}" "${RUSTUP_SHA256}"
}

# Run a command as the app user with the app user's HOME: runuser keeps the caller's
# HOME, and rustup, cargo and pip resolve their state from it.
run_as_app() {
  runuser -u "${APP_USER}" -- env HOME="${APP_HOME}" "$@"
}

main "$@"
