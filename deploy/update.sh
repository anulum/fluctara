#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Production update script
# Fluctara Production Update — exact-source gate, backup, build, migrate, restart.
# Run as root with FLUCTARA_RELEASE_SHA set to the full green-CI commit ID.
#
# Layout-robust: APP_DIR holds the venv and is the systemd WorkingDirectory; the
# git checkout is derived from it at runtime and may be APP_DIR itself (unified
# layout, as provisioned by setup.sh) or an ancestor (split prod layout:
# checkout /opt/fluctara, venv /opt/fluctara/app — see deploy/README.md).
set -euo pipefail

main() {
  echo "=== Fluctara Update ==="

  local release_sha="${FLUCTARA_RELEASE_SHA:-}"
  if [[ ! "${release_sha}" =~ ^[0-9a-f]{40}$ ]]; then
    echo "ABORT: FLUCTARA_RELEASE_SHA must be a full lowercase 40-character commit SHA." >&2
    return 1
  fi

  APP_DIR="${FLUCTARA_APP_DIR:-/opt/fluctara/app}"
  ENV_FILE="${FLUCTARA_ENV_FILE:-/etc/fluctara/fluctara.env}"
  BACKUP_BASE="${FLUCTARA_BACKUP_BASE:-/var/backups/fluctara}"
  STAGING_BASE="${FLUCTARA_STAGING_BASE:-/var/backups/fluctara/staging}"
  APP_USER="${FLUCTARA_APP_USER:-fluctara}"
  SERVICE="${FLUCTARA_SERVICE:-fluctara}"
  HEALTH_URL="${FLUCTARA_HEALTH_URL:-http://127.0.0.1:8000/health}"
  HEALTH_TIMEOUT="${FLUCTARA_HEALTH_TIMEOUT:-120}"
  # shellcheck disable=SC2016  # $PATH must expand in the app user's shell, not here
  RUST_PATH='export PATH="/home/fluctara/.cargo/bin:/root/.cargo/bin:$PATH";'
  VENV="${APP_DIR}/.venv"

  # The checkout may sit above APP_DIR — derive it, never assume they coincide.
  # Git commands run as the app user (the checkout owner) so root's
  # safe.directory protection cannot trip.
  REPO_DIR="$(run_as_app git -C "${APP_DIR}" rev-parse --show-toplevel)"

  # Refuse local overlays before fetching or backing up. Runtime data must be
  # gitignored or listed in the checkout's local .git/info/exclude.
  if [[ "$(run_as_app git -C "${REPO_DIR}" symbolic-ref --quiet --short HEAD)" != main ]] \
      || [[ -n "$(run_as_app git -C "${REPO_DIR}" status --porcelain --untracked-files=all)" ]]; then
    echo "ABORT: deployment checkout must be clean and on main." >&2
    return 1
  fi
  OLD_SHA="$(run_as_app git -C "${REPO_DIR}" rev-parse HEAD)"
  run_as_app git -C "${REPO_DIR}" fetch --no-tags origin main
  FETCHED_SHA="$(run_as_app git -C "${REPO_DIR}" rev-parse FETCH_HEAD)"
  if [[ "${FETCHED_SHA}" != "${release_sha}" ]]; then
    echo "ABORT: origin/main tip differs from FLUCTARA_RELEASE_SHA." >&2
    return 1
  fi
  if ! run_as_app git -C "${REPO_DIR}" merge-base --is-ancestor "${OLD_SHA}" "${release_sha}"; then
    echo "ABORT: selected release is not a fast-forward of the deployed checkout." >&2
    return 1
  fi

  # The env file is root-only readable; export it here and let runuser carry
  # the environment into the app user's processes (runuser without --login
  # preserves everything except HOME/SHELL/USER/LOGNAME).
  #
  # It is a systemd EnvironmentFile: systemd reads KEY=VALUE lines LITERALLY,
  # so credential values may contain $ ! ` * ~ and every other shell
  # metacharacter. `source` would expand those (aborting under set -u, or
  # silently mutating a password), so parse the file the way systemd does.
  while IFS= read -r env_line; do
    [[ "${env_line}" =~ ^[[:space:]]*(#|$) ]] && continue
    env_key="${env_line%%=*}"
    env_value="${env_line#*=}"
    if ! [[ "${env_key}" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; then
      echo "WARNING: skipping malformed env line (key ${env_key@Q})" >&2
      continue
    fi
    # systemd strips one level of matching surrounding quotes.
    if [[ "${env_value}" == \"*\" && ${#env_value} -ge 2 ]]; then
      env_value="${env_value:1:${#env_value}-2}"
    elif [[ "${env_value}" == \'*\' && ${#env_value} -ge 2 ]]; then
      env_value="${env_value:1:${#env_value}-2}"
    fi
    export "${env_key}=${env_value}"
  done < "${ENV_FILE}"

  APP_DB="${FLUCTARA_DB_PATH:?FLUCTARA_DB_PATH must be set}"
  AUTH_DB="${FLUCTARA_AUTH_DB_PATH:?FLUCTARA_AUTH_DB_PATH must be set}"
  BILLING_DB="${FLUCTARA_BILLING_DB_PATH:?FLUCTARA_BILLING_DB_PATH must be set}"
  MAIL_DB="${FLUCTARA_MAIL_DB_PATH:?FLUCTARA_MAIL_DB_PATH must be set}"
  RIGHTS_DB="${FLUCTARA_RIGHTS_DB_PATH:?FLUCTARA_RIGHTS_DB_PATH must be set}"
  DELIVERY_DB="${FLUCTARA_DELIVERY_DB_PATH:?FLUCTARA_DELIVERY_DB_PATH must be set}"
  EVIDENCE_GRAPH_DB="${FLUCTARA_EVIDENCE_GRAPH_DB_PATH:?FLUCTARA_EVIDENCE_GRAPH_DB_PATH must be set}"
  CLAIM_LIFECYCLE_DB="${FLUCTARA_CLAIM_LIFECYCLE_DB_PATH:?FLUCTARA_CLAIM_LIFECYCLE_DB_PATH must be set}"
  STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
  PREDEPLOY_BACKUP="${BACKUP_BASE}/predeploy/${STAMP}"
  GATE_BACKUP="${BACKUP_BASE}/premigration/${STAMP}"
  GATE_STAGING="${STAGING_BASE}/${STAMP}"

  # Evidence and claim authorities are lazy. Materialize empty SQLite files
  # before backup so a deployment with no traffic still protects the exact set.
  run_as_app "${VENV}/bin/python" -c \
    'import sqlite3, sys; [sqlite3.connect(path).close() for path in sys.argv[1:]]' \
    "${DELIVERY_DB}" "${EVIDENCE_GRAPH_DB}" "${CLAIM_LIFECYCLE_DB}"

  # Backup before code changes touch the checkout.
  run_as_app "${VENV}/bin/fluctara" ops sqlite-backup \
    --reason predeploy \
    --backup-root "${PREDEPLOY_BACKUP}" \
    --database "auth=${AUTH_DB}" \
    --database "billing=${BILLING_DB}" \
    --database "mail=${MAIL_DB}" \
    --database "rights=${RIGHTS_DB}" \
    --database "delivery=${DELIVERY_DB}" \
    --database "evidence-graph=${EVIDENCE_GRAPH_DB}" \
    --database "claim-lifecycle=${CLAIM_LIFECYCLE_DB}" \
    --database "app=${APP_DB}"

  # Deploy only the fetched, verified commit, even if remote main moves later.
  run_as_app git -C "${REPO_DIR}" merge --ff-only "${release_sha}"
  NEW_SHA="$(run_as_app git -C "${REPO_DIR}" rev-parse HEAD)"
  if [[ "${NEW_SHA}" != "${release_sha}" ]]; then
    echo "ABORT: checkout differs from FLUCTARA_RELEASE_SHA." >&2
    return 1
  fi
  echo "Checkout: ${OLD_SHA:0:7} -> ${NEW_SHA:0:7}"

  # Update Python deps + refresh the editable install (repo root -> app venv).
  cd "${REPO_DIR}"
  run_as_app "${VENV}/bin/pip" install -e ".[all]" --quiet

  # Rebuild the Rust extension only when its source moved.
  if [ "${FLUCTARA_FORCE_RUST:-0}" != "1" ] \
      && run_as_app git -C "${REPO_DIR}" diff --quiet "${OLD_SHA}" "${NEW_SHA}" -- fluctara-rs; then
    echo "Rust source unchanged — skipping maturin"
  else
    run_as_app bash -c "${RUST_PATH} cd '${REPO_DIR}/fluctara-rs' \
      && source '${VENV}/bin/activate' \
      && maturin develop --release -m crates/fluctara-python/Cargo.toml"
  fi

  # Rehearse + run migrations only when the migration tree moved; the DB is
  # already at head otherwise and the rehearsal restore costs minutes.
  if [ "${FLUCTARA_FORCE_MIGRATE:-0}" != "1" ] \
      && run_as_app git -C "${REPO_DIR}" diff --quiet "${OLD_SHA}" "${NEW_SHA}" -- src/fluctara/db/migrations; then
    echo "Migrations unchanged — skipping rehearsal + alembic"
  else
    run_as_app bash -c "source '${VENV}/bin/activate' && cd '${REPO_DIR}' && fluctara ops sqlite-safety-gate \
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
    run_as_app bash -c "source '${VENV}/bin/activate' && cd '${REPO_DIR}' && alembic upgrade head"
  fi

  # Validate the new code + extension + deps BEFORE touching the live service.
  cd "${APP_DIR}"
  run_as_app "${VENV}/bin/python" -c "from fluctara.server import create_app; import fluctara; app = create_app(); print(f'dry-run OK: fluctara {fluctara.__version__}, {len(app.routes)} routes')"

  # Restart and wait out the cold start (~40 s on the 2-vCPU box).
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

  echo "=== Update Complete ==="
  echo "Status: $(systemctl is-active "${SERVICE}")"
  curl -fsS "${HEALTH_URL}" | python3 -m json.tool
}

run_as_app() {
  runuser -u "${APP_USER:-${FLUCTARA_APP_USER:-fluctara}}" -- "$@"
}

# git merge rewrites this file mid-run; main() is fully parsed before execution
# and the trailing exit stops bash reading any further (possibly shifted) bytes.
main "$@"
exit
