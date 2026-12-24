#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara Production Rollback — return the host to the release before the current one.
# Run as root on the host: bash /opt/fluctara/app/deploy/rollback.sh; see deploy/README.md.
#
# deploy/update.sh keeps the tree of the last healthy release beside the application and, after a
# move to a newer Python, its environment too. When the two releases have different migrations,
# say what happens to the databases:
#   FLUCTARA_RESTORE_BACKUP=<directory>  restore this backup set; what was written since is lost
#   FLUCTARA_KEEP_DATABASES=1            run the previous release on the databases as they are
set -euo pipefail

main() {
  echo "=== Fluctara Rollback ==="
  local scripts
  scripts="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
  # shellcheck source=deploy/host_steps.sh
  source "${scripts}/host_steps.sh"
  # shellcheck source=deploy/env_file.sh
  source "${scripts}/env_file.sh"
  VENV="${APP_DIR}/.venv"
  PREVIOUS_TREE="${APP_DIR}-previous"

  local previous_sha environment
  previous_sha="$(cat "${PREVIOUS_TREE}/DEPLOYED_SHA" 2>/dev/null || true)"
  if [[ ! "${previous_sha}" =~ ^[0-9a-f]{40}$ ]]; then
    echo "ABORT: ${PREVIOUS_TREE} holds no complete release." >&2
    return 1
  fi
  environment="$(cat "${PREVIOUS_TREE}/.environment")"
  if [[ ! "${environment}" =~ ^\.venv(-[0-9]+(\.[0-9]+){1,2})?$ || ! -x "${APP_DIR}/${environment}/bin/python" ]]; then
    echo "ABORT: ${APP_DIR}/${environment}, the environment of release ${previous_sha:0:7}, does not exist." >&2
    return 1
  fi

  local restore="${FLUCTARA_RESTORE_BACKUP:-}"
  if [[ -z "${restore}" && "${FLUCTARA_KEEP_DATABASES:-0}" != 1 ]] \
      && ! diff <(list_migrations "${PREVIOUS_TREE}") <(list_migrations "${APP_DIR}"); then
    echo "ABORT: the releases have different migrations. Set FLUCTARA_RESTORE_BACKUP or FLUCTARA_KEEP_DATABASES=1." >&2
    return 1
  fi
  load_systemd_env_file "${ENV_FILE}"
  read_databases
  if [[ -n "${restore}" ]]; then
    run_as_app "${VENV}/bin/fluctara" ops sqlite-verify-backup --manifest "${restore}/manifest.json"
  fi

  echo "Release $(cat "${APP_DIR}/DEPLOYED_SHA") -> ${previous_sha}"
  WHAT_FAILED=rollback
  RESTORE_POINT="${BACKUP_BASE}/prerollback/${STAMP}"
  pause_writers
  # The release on disk made the backup set and knows the newest schema, so its own command
  # saves the present state and restores the old one before the tree changes.
  backup_databases prerollback "${VENV}"
  if [[ -n "${restore}" ]]; then restore_databases "${restore}"; fi

  local rust_differs=0
  if ! diff -rq -x target "${PREVIOUS_TREE}/fluctara-rs" "${APP_DIR}/fluctara-rs" >/dev/null; then rust_differs=1; fi
  sync_tree "${PREVIOUS_TREE}" "${APP_DIR}"
  if [[ "${environment}" == .venv ]]; then
    install_release "${APP_DIR}" "${VENV}"
    if [[ "${rust_differs}" == 1 ]]; then build_extension "${APP_DIR}" "${VENV}"; fi
  else
    # The environment is as the previous release left it, with its packages and its extension.
    run_as_app ln -sfT -- "${environment}" "${VENV}"
  fi
  write_job_units "${APP_DIR}"

  start_release "${previous_sha}"
  resume_writers
  local job
  for job in "${WRITER_JOBS[@]}"; do
    systemctl is-active --quiet "${job}.timer" || echo "Timer still stopped: ${job}.timer"
  done
  echo "=== Rollback Complete ==="
  echo "Deployed: ${previous_sha}"
}

# Print the names of a release's database migrations.
#
# Arguments:
#   $1  release tree
list_migrations() {
  (cd -- "$1/src/fluctara/db/migrations/versions" && printf '%s\n' *.py)
}

# Put every database of a backup set back in place of the present one.
#
# Arguments:
#   $1  directory of the backup set
restore_databases() {
  local data_dir roles store entry targets=()
  data_dir="$(dirname -- "${APP_DB}")"
  roles="$(python3 -c \
    'import json, sys; print(*(entry["role"] for entry in json.load(open(sys.argv[1]))["entries"]), sep="\n")' \
    "$1/manifest.json")"
  for entry in "${DATABASES[@]}"; do targets+=(--target "${entry}"); done
  for store in "${OPTIONAL_STORES[@]}"; do
    if grep -qx "${store}" <<< "${roles}"; then targets+=(--target "${store}=${data_dir}/${store}.db"); fi
  done
  run_as_app "${VENV}/bin/fluctara" ops sqlite-restore --manifest "$1/manifest.json" --replace "${targets[@]}"
}

main "$@"
