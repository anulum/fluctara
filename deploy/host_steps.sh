# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Steps that a release and a rollback share on the host
# shellcheck shell=bash
#
# Sourced by deploy/update.sh and deploy/rollback.sh. Sourcing it reads the settings of the host.

APP_DIR="${FLUCTARA_APP_DIR:-/opt/fluctara/app}"
APP_USER="${FLUCTARA_APP_USER:-fluctara}"
APP_HOME="${FLUCTARA_APP_HOME:-/home/${APP_USER}}"
ENV_FILE="${FLUCTARA_ENV_FILE:-/etc/fluctara/fluctara.env}"
BACKUP_BASE="${FLUCTARA_BACKUP_BASE:-/var/backups/fluctara}"
SERVICE="${FLUCTARA_SERVICE:-fluctara}"
SYSTEMD_DIR="${FLUCTARA_SYSTEMD_DIR:-/etc/systemd/system}"
HEALTH_URL="${FLUCTARA_HEALTH_URL:-http://127.0.0.1:8000/ready}"
HEALTH_TIMEOUT="${FLUCTARA_HEALTH_TIMEOUT:-120}"
JOB_TIMEOUT="${FLUCTARA_JOB_TIMEOUT:-120}"
# Every backup set of one run carries the same time.
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

# What belongs to the host and not to a release: no sync touches or removes these paths.
RUNTIME_EXCLUDES=(
  --exclude=/.venv
  --exclude=/.venv-*/
  --exclude=/fluctara-rs/target/
  --exclude=/DEPLOYED_SHA
  --exclude=/.environment
  --exclude=__pycache__/
  --exclude=*.egg-info/
)

# The jobs that write to the databases beside the service; each has a timer and a service unit.
WRITER_JOBS=(fluctara-mail-deliver fluctara-user-statistics fluctara-consent-proof-retention)
PAUSED_TIMERS=()
# Stores that the service creates beside app.db on first use.
OPTIONAL_STORES=(sessions outcomes arsis_profiles)

# Read where the eight databases are from the environment file's variables.
read_databases() {
  APP_DB="${FLUCTARA_DB_PATH:?FLUCTARA_DB_PATH must be set}"
  DATABASES=(
    "auth=${FLUCTARA_AUTH_DB_PATH:?FLUCTARA_AUTH_DB_PATH must be set}"
    "billing=${FLUCTARA_BILLING_DB_PATH:?FLUCTARA_BILLING_DB_PATH must be set}"
    "mail=${FLUCTARA_MAIL_DB_PATH:?FLUCTARA_MAIL_DB_PATH must be set}"
    "rights=${FLUCTARA_RIGHTS_DB_PATH:?FLUCTARA_RIGHTS_DB_PATH must be set}"
    "delivery=${FLUCTARA_DELIVERY_DB_PATH:?FLUCTARA_DELIVERY_DB_PATH must be set}"
    "evidence-graph=${FLUCTARA_EVIDENCE_GRAPH_DB_PATH:?FLUCTARA_EVIDENCE_GRAPH_DB_PATH must be set}"
    "claim-lifecycle=${FLUCTARA_CLAIM_LIFECYCLE_DB_PATH:?FLUCTARA_CLAIM_LIFECYCLE_DB_PATH must be set}"
    "app=${APP_DB}"
  )
}

# Back up the eight databases, and the stores that the service creates beside them on first use,
# as one verified set in ${BACKUP_BASE}/<reason>/${STAMP}.
#
# Arguments:
#   $1  reason that the manifest records
#   $2  Python environment whose command makes it
backup_databases() {
  local data_dir store entry databases=()
  data_dir="$(dirname -- "${APP_DB}")"
  for entry in "${DATABASES[@]}"; do databases+=(--database "${entry}"); done
  for store in "${OPTIONAL_STORES[@]}"; do
    if [ -f "${data_dir}/${store}.db" ]; then databases+=(--database "${store}=${data_dir}/${store}.db"); fi
  done
  run_as_app "$2/bin/fluctara" ops sqlite-backup --reason "$1" \
    --backup-root "${BACKUP_BASE}/$1/${STAMP}" "${databases[@]}"
}

# Stop everything that writes to the databases: first the timers, then the service. A job that is
# already running is left to finish, because a killed mail job may send a message twice.
pause_writers() {
  local job state deadline
  for job in "${WRITER_JOBS[@]}"; do
    if systemctl is-active --quiet "${job}.timer"; then PAUSED_TIMERS+=("${job}.timer"); fi
  done
  if [ "${#PAUSED_TIMERS[@]}" -gt 0 ]; then systemctl stop "${PAUSED_TIMERS[@]}"; fi
  deadline=$((SECONDS + JOB_TIMEOUT))
  for job in "${WRITER_JOBS[@]}"; do
    while true; do
      state="$(systemctl show --property=ActiveState --value "${job}.service")" || state=unknown
      case "${state}" in inactive | failed) break ;; esac
      if [ "${SECONDS}" -ge "${deadline}" ]; then
        echo "ABORT: ${job}.service is still ${state} after ${JOB_TIMEOUT}s; ${SERVICE} was not stopped." >&2
        if [ "${#PAUSED_TIMERS[@]}" -gt 0 ]; then systemctl start "${PAUSED_TIMERS[@]}"; fi
        return 1
      fi
      sleep 1
    done
  done
  trap report_pause EXIT
  PAUSED_AT="${SECONDS}"
  systemctl stop "${SERVICE}"
}

# Start the timers that pause_writers stopped and say how long the service was down.
resume_writers() {
  if [ "${#PAUSED_TIMERS[@]}" -gt 0 ]; then systemctl start "${PAUSED_TIMERS[@]}"; fi
  echo "Service was stopped for $((SECONDS - PAUSED_AT))s"
}

# On a failure after the stop, say what does not run and where the backup is. WHAT_FAILED names
# the operation and RESTORE_POINT the backup directory.
report_pause() {
  local status=$?
  if [ "${status}" -ne 0 ]; then
    echo "The ${WHAT_FAILED} failed after ${SERVICE} was stopped: see \"When a release fails\" in deploy/README.md." >&2
    echo "Timers still stopped: ${PAUSED_TIMERS[*]:-none}. Backup: ${RESTORE_POINT}" >&2
  fi
}

# Record the release that is now on disk, start it, wait out the cold start and require that the
# service reports exactly this release: any other answer means it did not start from this tree.
#
# Arguments:
#   $1  full commit ID
start_release() {
  local deadline served
  printf '%s\n' "$1" | run_as_app tee "${APP_DIR}/DEPLOYED_SHA" >/dev/null
  systemctl restart "${SERVICE}"
  echo "Waiting for ${HEALTH_URL} (timeout ${HEALTH_TIMEOUT}s)"
  deadline=$((SECONDS + HEALTH_TIMEOUT))
  until served="$(served_release)"; do
    if [ "${SECONDS}" -ge "${deadline}" ]; then
      echo "ERROR: ${SERVICE} not healthy within ${HEALTH_TIMEOUT}s" >&2
      systemctl status "${SERVICE}" --no-pager >&2 || true
      return 1
    fi
    sleep 3
  done
  if [[ "${served}" != "$1" ]]; then
    echo "ERROR: ${SERVICE} reports release ${served:-none}, not $1" >&2
    return 1
  fi
  trap - EXIT
  echo "Healthy: ${SERVICE} serves $1"
}

# Print the release that the service reports; fails while the service is not ready.
served_release() {
  local health
  health="$(curl -fsS "${HEALTH_URL}" 2>/dev/null)" || return 1
  python3 -c 'import json, sys; print(json.loads(sys.argv[1]).get("release", ""))' "${health}" || true
}

# Make one tree equal to another; the paths that belong to the host stay.
#
# Arguments:
#   $1  source tree
#   $2  target tree
sync_tree() {
  run_as_app rsync -a --checksum --delete "${RUNTIME_EXCLUDES[@]}" "$1/" "$2/"
}

# Print the full version of an environment's interpreter; fails when it does not run.
#
# Arguments:
#   $1  Python environment
python_version() {
  run_as_app "$1/bin/python" -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])' 2>/dev/null
}

# Install a release tree into an environment: the hash-pinned runtime dependency set that the
# runtime SBOM describes, then the project itself without resolving any version range anew.
#
# Arguments:
#   $1  release tree
#   $2  Python environment
install_release() {
  local python
  python="$(python_version "$2")"
  python="${python%.*}"
  run_as_app env --chdir="$1" "$2/bin/pip" install --require-hashes \
    -r "docs/trust/sbom/requirements-runtime-py${python}.txt" --quiet
  run_as_app env --chdir="$1" "$2/bin/pip" install --no-deps -e . --quiet
}

# Write the units of the statistics and consent-proof jobs as a release tree defines them, so
# that an existing host gets them as a fresh host gets them from setup.sh.
#
# Arguments:
#   $1  release tree
write_job_units() {
  local data_dir
  data_dir="$(dirname -- "${APP_DB}")"
  # shellcheck source=deploy/user_statistics_units.sh
  source "$1/deploy/user_statistics_units.sh"
  # shellcheck source=deploy/consent_proof_units.sh
  source "$1/deploy/consent_proof_units.sh"
  write_user_statistics_units "${SYSTEMD_DIR}" "${APP_DIR}" "${ENV_FILE}" "${data_dir}"
  write_consent_proof_units "${SYSTEMD_DIR}" "${APP_DIR}" "${ENV_FILE}" "${data_dir}"
  systemctl daemon-reload
}

# Build the Rust extension into an environment. The host is shared, so the build gets two jobs at
# low priority; its cache stays with the application.
#
# Arguments:
#   $1  tree with the source
#   $2  Python environment
build_extension() {
  run_as_app env --chdir="$1/fluctara-rs" VIRTUAL_ENV="$2" PATH="${APP_HOME}/.cargo/bin:$2/bin:${PATH}" \
    CARGO_BUILD_JOBS="${FLUCTARA_CARGO_BUILD_JOBS:-2}" CARGO_TARGET_DIR="${APP_DIR}/fluctara-rs/target" \
    nice -n 15 maturin develop --release -m crates/fluctara-python/Cargo.toml
}

# Run a command with an environment's programs first on PATH.
#
# Arguments:
#   $1  Python environment
#   $2  working directory
#   $@  the command
in_environment() {
  run_as_app env --chdir="$2" VIRTUAL_ENV="$1" PATH="$1/bin:${PATH}" "${@:3}"
}

# Run a command as the app user with the app user's HOME: runuser keeps the caller's
# HOME, and cargo, rustup and pip resolve their state from it.
run_as_app() {
  runuser -u "${APP_USER}" -- env HOME="${APP_HOME}" "$@"
}
