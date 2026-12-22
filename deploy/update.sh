#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Production update script
# Fluctara Production Update — apply a staged release tree: verify, sync, build, stop, backup, migrate, start.
# Run as root on the host with FLUCTARA_RELEASE_SHA (full green-CI commit ID) and FLUCTARA_STAGED_TREE
# (the directory deploy/release.sh staged from that commit, named after it, with its manifest beside it).
# deploy/release.sh streams this script from the same commit; see deploy/README.md.
#
# The host keeps no Git checkout: APP_DIR holds the exact committed tree plus the runtime-only paths
# listed in RUNTIME_EXCLUDES, which the sync never touches.
set -euo pipefail

# The runtime dependency lock, relative to the application tree.
RUNTIME_LOCK=docs/trust/sbom/requirements-runtime-py3.14.txt

RUNTIME_EXCLUDES=(
  --exclude=/.venv/
  --exclude=/fluctara-rs/target/
  --exclude=/DEPLOYED_SHA
  --exclude=__pycache__/
  --exclude=*.egg-info/
)

# The jobs that write to the databases beside the service; each has a timer and a service unit.
WRITER_JOBS=(fluctara-mail-deliver fluctara-user-statistics fluctara-consent-proof-retention)
PAUSED_TIMERS=()

main() {
  echo "=== Fluctara Update ==="

  local release_sha="${FLUCTARA_RELEASE_SHA:-}"
  if [[ ! "${release_sha}" =~ ^[0-9a-f]{40}$ ]]; then
    echo "ABORT: FLUCTARA_RELEASE_SHA must be a full lowercase 40-character commit SHA." >&2
    return 1
  fi
  STAGED_TREE="${FLUCTARA_STAGED_TREE:-}"
  if [[ -z "${STAGED_TREE}" || ! -d "${STAGED_TREE}" ]]; then
    echo "ABORT: FLUCTARA_STAGED_TREE must name the staged release directory." >&2
    return 1
  fi
  STAGED_TREE="${STAGED_TREE%/}"
  if [[ "$(basename "${STAGED_TREE}")" != "${release_sha}" ]]; then
    echo "ABORT: the staged release directory is not named after FLUCTARA_RELEASE_SHA." >&2
    return 1
  fi
  MANIFEST="${STAGED_TREE}.sha256"

  APP_DIR="${FLUCTARA_APP_DIR:-/opt/fluctara/app}"
  ENV_FILE="${FLUCTARA_ENV_FILE:-/etc/fluctara/fluctara.env}"
  BACKUP_BASE="${FLUCTARA_BACKUP_BASE:-/var/backups/fluctara}"
  STAGING_BASE="${FLUCTARA_STAGING_BASE:-/var/backups/fluctara/staging}"
  APP_USER="${FLUCTARA_APP_USER:-fluctara}"
  APP_HOME="${FLUCTARA_APP_HOME:-/home/${APP_USER}}"
  SERVICE="${FLUCTARA_SERVICE:-fluctara}"
  SYSTEMD_DIR="${FLUCTARA_SYSTEMD_DIR:-/etc/systemd/system}"
  HEALTH_URL="${FLUCTARA_HEALTH_URL:-http://127.0.0.1:8000/ready}"
  HEALTH_TIMEOUT="${FLUCTARA_HEALTH_TIMEOUT:-120}"
  JOB_TIMEOUT="${FLUCTARA_JOB_TIMEOUT:-120}"
  # The host is shared: the Rust build gets two jobs at low priority.
  BUILD_JOBS="${FLUCTARA_CARGO_BUILD_JOBS:-2}"
  RUST_PATH="export PATH=\"${APP_HOME}/.cargo/bin:\$PATH\";"
  VENV="${APP_DIR}/.venv"

  # The staged tree must be byte for byte the tree release.sh exported from the selected commit.
  if [[ ! -f "${MANIFEST}" ]] \
      || ! (cd "${STAGED_TREE}" && find . -type f -print0 | sort -z | xargs -0 -r sha256sum) \
        | cmp -s - "${MANIFEST}"; then
    echo "ABORT: the staged release tree differs from its manifest." >&2
    return 1
  fi

  # The release must run on the interpreter of the live environment. Otherwise the
  # sync below would leave the new tree beside a venv that cannot install it.
  local required running
  required="$(sed -n 's/^requires-python = ">=\([0-9][0-9]*\.[0-9][0-9]*\)\(\.[0-9]*\)*"$/\1/p' \
    "${STAGED_TREE}/pyproject.toml")"
  running="$(run_as_app "${VENV}/bin/python" -c \
    'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null || true)"
  if [[ -z "${required}" || "${running}" != "${required}" ]]; then
    echo "ABORT: release ${release_sha:0:7} requires Python ${required:-(undeclared)}," \
      "but ${VENV} runs Python ${running:-(unavailable)}." >&2
    echo "Recreate the environment with that interpreter first (deploy/README.md)." >&2
    return 1
  fi
  OLD_SHA="$(cat "${APP_DIR}/DEPLOYED_SHA" 2>/dev/null || echo unknown)"

  # The env file is root-only readable: export it here, literally, and let
  # runuser carry it into the app user's processes. The loader comes from the
  # release tree just verified against its manifest.
  # shellcheck source=deploy/env_file.sh
  source "${STAGED_TREE}/deploy/env_file.sh"
  # shellcheck source=deploy/user_statistics_units.sh
  source "${STAGED_TREE}/deploy/user_statistics_units.sh"
  # shellcheck source=deploy/consent_proof_units.sh
  source "${STAGED_TREE}/deploy/consent_proof_units.sh"
  load_systemd_env_file "${ENV_FILE}"

  APP_DB="${FLUCTARA_DB_PATH:?FLUCTARA_DB_PATH must be set}"
  AUTH_DB="${FLUCTARA_AUTH_DB_PATH:?FLUCTARA_AUTH_DB_PATH must be set}"
  BILLING_DB="${FLUCTARA_BILLING_DB_PATH:?FLUCTARA_BILLING_DB_PATH must be set}"
  MAIL_DB="${FLUCTARA_MAIL_DB_PATH:?FLUCTARA_MAIL_DB_PATH must be set}"
  RIGHTS_DB="${FLUCTARA_RIGHTS_DB_PATH:?FLUCTARA_RIGHTS_DB_PATH must be set}"
  DELIVERY_DB="${FLUCTARA_DELIVERY_DB_PATH:?FLUCTARA_DELIVERY_DB_PATH must be set}"
  EVIDENCE_GRAPH_DB="${FLUCTARA_EVIDENCE_GRAPH_DB_PATH:?FLUCTARA_EVIDENCE_GRAPH_DB_PATH must be set}"
  CLAIM_LIFECYCLE_DB="${FLUCTARA_CLAIM_LIFECYCLE_DB_PATH:?FLUCTARA_CLAIM_LIFECYCLE_DB_PATH must be set}"
  STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
  DATABASES=(
    --database "auth=${AUTH_DB}"
    --database "billing=${BILLING_DB}"
    --database "mail=${MAIL_DB}"
    --database "rights=${RIGHTS_DB}"
    --database "delivery=${DELIVERY_DB}"
    --database "evidence-graph=${EVIDENCE_GRAPH_DB}"
    --database "claim-lifecycle=${CLAIM_LIFECYCLE_DB}"
    --database "app=${APP_DB}"
  )
  TRIAL_BACKUP="${BACKUP_BASE}/trial/${STAMP}"
  PREDEPLOY_BACKUP="${BACKUP_BASE}/predeploy/${STAMP}"
  GATE_BACKUP="${BACKUP_BASE}/premigration/${STAMP}"
  GATE_STAGING="${STAGING_BASE}/${STAMP}"

  # Classify the release by content before anything is touched: an itemized line
  # starting with ">f" or "cf" is a file the sync would write, "*deleting" a path it
  # would remove; ".f..t" (time only) is not a change. The tree holds no symlinks.
  CHANGED="$(run_as_app rsync -a --checksum --delete --dry-run --out-format='%i %n' \
    "${RUNTIME_EXCLUDES[@]}" "${STAGED_TREE}/" "${APP_DIR}/" \
    | awk '/^[>c]f/ || /^\*deleting/ { sub(/^[^ ]+ +/, ""); print }')"
  echo "Release ${OLD_SHA:0:7} -> ${release_sha:0:7}: $(grep -c . <<< "${CHANGED}" || true) changed path(s)"

  # Evidence and claim authorities are lazy. Materialize empty SQLite files
  # before backup so a deployment with no traffic still protects the exact set.
  run_as_app "${VENV}/bin/python" -c \
    'import sqlite3, sys; [sqlite3.connect(path).close() for path in sys.argv[1:]]' \
    "${DELIVERY_DB}" "${EVIDENCE_GRAPH_DB}" "${CLAIM_LIFECYCLE_DB}"

  # Try the backup while the service still runs and nothing has changed, so that a full disk
  # or an unreadable database stops the release here. The copies are taken one after another
  # under a writing service and may not fit together: never restore from this set.
  backup_databases trial "${TRIAL_BACKUP}"

  # Make the application tree equal to the staged tree; runtime-only paths stay.
  run_as_app rsync -a --checksum --delete "${RUNTIME_EXCLUDES[@]}" "${STAGED_TREE}/" "${APP_DIR}/"

  # Install the hash-pinned runtime dependency set the runtime SBOM describes, then
  # refresh the editable install without resolving any version range anew.
  cd "${APP_DIR}"
  run_as_app "${VENV}/bin/pip" install --require-hashes -r "${RUNTIME_LOCK}" --quiet
  run_as_app "${VENV}/bin/pip" install --no-deps -e . --quiet

  # Rebuild the Rust extension only when its source moved.
  if [ "${FLUCTARA_FORCE_RUST:-0}" != "1" ] && ! grep -q '^fluctara-rs/' <<< "${CHANGED}"; then
    echo "Rust source unchanged — skipping maturin"
  else
    run_as_app bash -c "${RUST_PATH} cd '${APP_DIR}/fluctara-rs' \
      && source '${VENV}/bin/activate' \
      && CARGO_BUILD_JOBS='${BUILD_JOBS}' nice -n 15 maturin develop --release -m crates/fluctara-python/Cargo.toml"
  fi

  # Rehearse the migrations on restored copies, only when the migration tree moved; the DB is
  # already at head otherwise and the rehearsal restore costs minutes.
  local migrate=1
  if [ "${FLUCTARA_FORCE_MIGRATE:-0}" != "1" ] && ! grep -q '^src/fluctara/db/migrations/' <<< "${CHANGED}"; then
    echo "Migrations unchanged — skipping rehearsal + alembic"
    migrate=0
  else
    run_as_app bash -c "source '${VENV}/bin/activate' && cd '${APP_DIR}' && fluctara ops sqlite-safety-gate \
      --reason premigration \
      --backup-root '${GATE_BACKUP}' \
      --staging-root '${GATE_STAGING}' \
      --database 'auth=${AUTH_DB}' \
      --database 'billing=${BILLING_DB}' \
      --database 'mail=${MAIL_DB}' \
      --database 'rights=${RIGHTS_DB}' \
      --database 'delivery=${DELIVERY_DB}' \
      --database 'evidence-graph=${EVIDENCE_GRAPH_DB}' \
      --database 'claim-lifecycle=${CLAIM_LIFECYCLE_DB}' \
      --database 'app=${APP_DB}' \
      --migration-command 'alembic upgrade head' \
      --smoke-command 'python validation/scripts/smoke_test.py'"
  fi

  # Validate the new code + extension + deps BEFORE touching the live service.
  run_as_app "${VENV}/bin/python" -c "from fluctara.server import create_app; import fluctara; app = create_app(); print(f'dry-run OK: fluctara {fluctara.__version__}, {len(app.routes)} routes')"

  # From here on nothing writes to the databases until the new release starts. One backup of
  # all eight stores now holds one moment: a restore cannot bring back what was erased meanwhile.
  pause_writers
  backup_databases predeploy "${PREDEPLOY_BACKUP}"
  run_as_app rm -rf -- "${TRIAL_BACKUP:?}"
  if [ "${migrate}" = 1 ]; then
    run_as_app bash -c "source '${VENV}/bin/activate' && cd '${APP_DIR}' && alembic upgrade head"
  fi

  # The daily statistics snapshot units: written from this release, so an existing
  # host gets them on update as a fresh host gets them on setup.
  write_user_statistics_units "${SYSTEMD_DIR}" "${APP_DIR}" "${ENV_FILE}" "$(dirname "${APP_DB}")"
  write_consent_proof_units "${SYSTEMD_DIR}" "${APP_DIR}" "${ENV_FILE}" "$(dirname "${APP_DB}")"
  systemctl daemon-reload
  systemctl enable --now fluctara-user-statistics.timer
  systemctl enable --now fluctara-consent-proof-retention.timer

  # The tree now on disk is the release: record it before the restart.
  printf '%s\n' "${release_sha}" | run_as_app tee "${APP_DIR}/DEPLOYED_SHA" >/dev/null

  # Start the new release and wait out the cold start.
  systemctl restart "${SERVICE}"
  echo "Waiting for ${HEALTH_URL} (timeout ${HEALTH_TIMEOUT}s)"
  DEADLINE=$((SECONDS + HEALTH_TIMEOUT))
  until curl -fsS "${HEALTH_URL}" >/dev/null 2>&1; do
    if [ "${SECONDS}" -ge "${DEADLINE}" ]; then
      echo "ERROR: ${SERVICE} not healthy within ${HEALTH_TIMEOUT}s" >&2
      systemctl status "${SERVICE}" --no-pager >&2 || true
      exit 1
    fi
    sleep 3
  done

  # The service must report the release just recorded; any other answer means the
  # process did not start from this tree.
  local health served
  health="$(curl -fsS "${HEALTH_URL}" || true)"
  served="$(python3 -c 'import json, sys; print(json.loads(sys.argv[1]).get("release", ""))' "${health}" || true)"
  if [[ "${served}" != "${release_sha}" ]]; then
    echo "ERROR: ${SERVICE} reports release ${served:-none}, not ${release_sha}" >&2
    exit 1
  fi

  trap - EXIT
  if [ "${#PAUSED_TIMERS[@]}" -gt 0 ]; then systemctl start "${PAUSED_TIMERS[@]}"; fi
  echo "Service was stopped for $((SECONDS - PAUSED_AT))s"

  # The staged copy has served its purpose once the release is healthy.
  rm -rf -- "${STAGED_TREE:?}" "${MANIFEST:?}"

  echo "=== Update Complete ==="
  echo "Deployed: ${release_sha}"
  echo "Status: $(systemctl is-active "${SERVICE}")"
  echo "Health: ${health}"
}

# Back up the eight databases, and the stores that the service creates beside them on first use,
# as one verified set.
#
# Arguments:
#   $1  reason that the manifest records
#   $2  directory for the set
backup_databases() {
  local data_dir store databases=("${DATABASES[@]}")
  data_dir="$(dirname -- "${APP_DB}")"
  for store in sessions outcomes arsis_profiles; do
    if [ -f "${data_dir}/${store}.db" ]; then databases+=(--database "${store}=${data_dir}/${store}.db"); fi
  done
  run_as_app "${VENV}/bin/fluctara" ops sqlite-backup --reason "$1" --backup-root "$2" "${databases[@]}"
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

# On a failure after the stop, say what does not run and where the backup is.
report_pause() {
  local status=$?
  if [ "${status}" -ne 0 ]; then
    echo "The release failed after ${SERVICE} was stopped: see \"When a release fails\" in deploy/README.md." >&2
    echo "Timers still stopped: ${PAUSED_TIMERS[*]:-none}. Backup: ${PREDEPLOY_BACKUP}" >&2
  fi
}

# Run a command as the app user with the app user's HOME: runuser keeps the caller's
# HOME, and cargo, rustup and pip resolve their state from it.
run_as_app() {
  local user="${APP_USER:-${FLUCTARA_APP_USER:-fluctara}}"
  runuser -u "${user}" -- env HOME="${APP_HOME:-${FLUCTARA_APP_HOME:-/home/${user}}}" "$@"
}

main "$@"
