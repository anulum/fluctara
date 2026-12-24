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
# listed in RUNTIME_EXCLUDES (deploy/host_steps.sh), which the sync never touches.
#
# FLUCTARA_MOVE_PYTHON=1 lets a release that names a newer interpreter, a patch release included,
# build its environment beside the running one and switch to it while the service is stopped.
set -euo pipefail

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

  # The staged tree must be byte for byte the tree release.sh exported from the selected commit.
  if [[ ! -f "${MANIFEST}" ]] \
      || ! (cd "${STAGED_TREE}" && find . -type f -print0 | sort -z | xargs -0 -r sha256sum) \
        | cmp -s - "${MANIFEST}"; then
    echo "ABORT: the staged release tree differs from its manifest." >&2
    return 1
  fi
  # shellcheck source=deploy/host_steps.sh
  source "${STAGED_TREE}/deploy/host_steps.sh"
  VENV="${APP_DIR}/.venv"
  PREVIOUS_TREE="${APP_DIR}-previous"
  local staging_base="${FLUCTARA_STAGING_BASE:-/var/backups/fluctara/staging}"

  # The release is built in place when the live environment satisfies its Python floor. A move to
  # the interpreter it names has to be asked for: that builds the staged tree in an environment of
  # its own, because neither source nor interpreter may change under the running service.
  local required running
  # shellcheck source=deploy/python_environment.sh
  source "${STAGED_TREE}/deploy/python_environment.sh"
  TREE="${APP_DIR}"
  ENVIRONMENT="${VENV}"
  MOVING=0
  required="$(sed -n 's/^requires-python = ">=\([0-9][0-9]*\.[0-9][0-9]*\)\(\.[0-9]*\)*"$/\1/p' \
    "${STAGED_TREE}/pyproject.toml")"
  running="$(python_version "${VENV}" || true)"
  if [[ "${FLUCTARA_MOVE_PYTHON:-0}" == 1 && -n "${running}" && "${running}" != "${PRODUCTION_PYTHON}" \
      && "${PRODUCTION_PYTHON%.*}" == "${required}" ]]; then
    # A link already names the environment that stays; a directory gets the name of its version.
    if [[ -L "${VENV}" ]]; then
      KEPT_ENVIRONMENT="${APP_DIR}/$(readlink -- "${VENV}")"
    else
      KEPT_ENVIRONMENT="${APP_DIR}/.venv-${running}"
      if [[ -e "${KEPT_ENVIRONMENT}" ]]; then
        echo "ABORT: ${KEPT_ENVIRONMENT} exists already; the running environment would be kept there." >&2
        return 1
      fi
    fi
    TREE="${STAGED_TREE}"
    ENVIRONMENT="${APP_DIR}/.venv-${PRODUCTION_PYTHON}"
    MOVING=1
  elif [[ -z "${required}" || "${running%.*}" != "${required}" ]]; then
    echo "ABORT: release ${release_sha:0:7} requires Python ${required:-(undeclared)}," \
      "but ${VENV} runs Python ${running:-(unavailable)}." >&2
    echo "FLUCTARA_MOVE_PYTHON=1 moves the host to Python ${PRODUCTION_PYTHON} (deploy/README.md)." >&2
    return 1
  fi
  OLD_SHA="$(cat "${APP_DIR}/DEPLOYED_SHA" 2>/dev/null || echo unknown)"

  # The env file is root-only readable: export it here, literally, and let
  # runuser carry it into the app user's processes. The loader comes from the
  # release tree just verified against its manifest.
  # shellcheck source=deploy/env_file.sh
  source "${STAGED_TREE}/deploy/env_file.sh"
  load_systemd_env_file "${ENV_FILE}"

  read_databases
  TRIAL_BACKUP="${BACKUP_BASE}/trial/${STAMP}"
  RESTORE_POINT="${BACKUP_BASE}/predeploy/${STAMP}"
  GATE_BACKUP="${BACKUP_BASE}/premigration/${STAMP}"
  GATE_STAGING="${staging_base}/${STAMP}"

  # Classify the release by content before anything is touched: an itemized line
  # starting with ">f" or "cf" is a file the sync would write, "*deleting" a path it
  # would remove; ".f..t" (time only) is not a change. The tree holds no symlinks.
  CHANGED="$(run_as_app rsync -a --checksum --delete --dry-run --out-format='%i %n' \
    "${RUNTIME_EXCLUDES[@]}" "${STAGED_TREE}/" "${APP_DIR}/" \
    | awk '/^[>c]f/ || /^\*deleting/ { sub(/^[^ ]+ +/, ""); print }')"
  echo "Release ${OLD_SHA:0:7} -> ${release_sha:0:7}: $(grep -c . <<< "${CHANGED}" || true) changed path(s)"

  # The service creates these four on first use. Create the missing ones before the backup, so
  # that a deployment with no traffic still protects the exact set.
  run_as_app "${VENV}/bin/python" -c \
    'import sqlite3, sys; [sqlite3.connect(path).close() for path in sys.argv[1:]]' \
    "${FLUCTARA_RIGHTS_DB_PATH}" "${FLUCTARA_DELIVERY_DB_PATH}" \
    "${FLUCTARA_EVIDENCE_GRAPH_DB_PATH}" "${FLUCTARA_CLAIM_LIFECYCLE_DB_PATH}"

  # Try the backup while the service still runs and nothing has changed, so that a full disk
  # or an unreadable database stops the release here. The copies are taken one after another
  # under a writing service and may not fit together: never restore from this set.
  backup_databases trial "${VENV}"
  keep_previous_tree

  if [ "${MOVING}" = 1 ]; then
    create_python_environment "${ENVIRONMENT}" "${APP_DIR}" "${STAGED_TREE}"
    # The editable install is repeated from its final place while the service is stopped: fetch
    # what that needs now, so that it depends on no network then.
    BUILD_TOOLS="${ENVIRONMENT}/build-tools"
    local declared build_requires
    declared="$(python3 -c \
      'import sys, tomllib; print(*tomllib.load(open(sys.argv[1], "rb"))["build-system"]["requires"], sep="\n")' \
      "${STAGED_TREE}/pyproject.toml")"
    mapfile -t build_requires <<< "${declared}"
    run_as_app "${ENVIRONMENT}/bin/pip" download --quiet --dest "${BUILD_TOOLS}" "${build_requires[@]}" "editables~=0.3"
  else
    # Make the application tree equal to the staged tree; runtime-only paths stay.
    sync_tree "${STAGED_TREE}" "${APP_DIR}"
  fi

  install_release "${TREE}" "${ENVIRONMENT}"

  # Rebuild the Rust extension only when its source moved or the environment is new.
  if [ "${FLUCTARA_FORCE_RUST:-0}" != "1" ] && [ "${MOVING}" = 0 ] \
      && ! grep -q '^fluctara-rs/' <<< "${CHANGED}"; then
    echo "Rust source unchanged — skipping maturin"
  else
    build_extension "${TREE}" "${ENVIRONMENT}"
  fi

  # Rehearse the migrations on restored copies, only when the migration tree moved; the DB is
  # already at head otherwise and the rehearsal restore costs minutes.
  local migrate=1
  if [ "${FLUCTARA_FORCE_MIGRATE:-0}" != "1" ] && ! grep -q '^src/fluctara/db/migrations/' <<< "${CHANGED}"; then
    echo "Migrations unchanged — skipping rehearsal + alembic"
    migrate=0
  else
    local entry gate=(fluctara ops sqlite-safety-gate --reason premigration
      --backup-root "${GATE_BACKUP}" --staging-root "${GATE_STAGING}")
    for entry in "${DATABASES[@]}"; do gate+=(--database "${entry}"); done
    gate+=(--migration-command "alembic upgrade head" --smoke-command "python validation/scripts/smoke_test.py")
    in_environment "${ENVIRONMENT}" "${TREE}" "${gate[@]}"
  fi

  # Validate the new code + extension + deps BEFORE touching the live service.
  run_as_app env --chdir="${TREE}" "${ENVIRONMENT}/bin/python" -c "from fluctara.server import create_app; import fluctara; app = create_app(); print(f'dry-run OK: fluctara {fluctara.__version__}, {len(app.routes)} routes')"

  # From here on nothing writes to the databases until the new release starts. One backup of
  # all eight stores now holds one moment: a restore cannot bring back what was erased meanwhile.
  WHAT_FAILED=release
  pause_writers
  backup_databases predeploy "${ENVIRONMENT}"
  run_as_app rm -rf -- "${TRIAL_BACKUP:?}"
  if [ "${MOVING}" = 1 ]; then switch_environment; fi
  if [ "${migrate}" = 1 ]; then
    in_environment "${VENV}" "${APP_DIR}" alembic upgrade head
  fi

  write_job_units "${APP_DIR}"
  systemctl enable --now fluctara-user-statistics.timer
  systemctl enable --now fluctara-consent-proof-retention.timer

  start_release "${release_sha}"
  resume_writers

  # The staged copy has served its purpose once the release is healthy.
  rm -rf -- "${STAGED_TREE:?}" "${MANIFEST:?}"

  echo "=== Update Complete ==="
  echo "Deployed: ${release_sha}"
  echo "Status: $(systemctl is-active "${SERVICE}")"
  running="$(python_version "${VENV}")"
  echo "Python: ${running}"
  if [[ "${running}" != "${PRODUCTION_PYTHON}" ]]; then
    echo "This release names Python ${PRODUCTION_PYTHON}: FLUCTARA_MOVE_PYTHON=1 moves the host (deploy/README.md)."
  fi
}

# Keep the tree of the running release beside the application, for deploy/rollback.sh. A copy
# that exists stays when an interrupted attempt may have mixed the new source into the
# application, and when the running release does not answer and so is not one to return to.
keep_previous_tree() {
  if [[ "$(cat "${PREVIOUS_TREE}/DEPLOYED_SHA" 2>/dev/null || true)" == "${OLD_SHA}" ]]; then return 0; fi
  if [[ "$(served_release || true)" != "${OLD_SHA}" ]]; then
    echo "${SERVICE} does not report ${OLD_SHA}: ${PREVIOUS_TREE} stays as it is"
    return 0
  fi
  install -d -o "${APP_USER}" -g "${APP_USER}" -m 0755 "${PREVIOUS_TREE}"
  run_as_app rm -f -- "${PREVIOUS_TREE}/DEPLOYED_SHA"
  sync_tree "${APP_DIR}" "${PREVIOUS_TREE}"
  name_previous_environment "${VENV}"
  # Written last: without it the copy counts as incomplete.
  printf '%s\n' "${OLD_SHA}" | run_as_app tee "${PREVIOUS_TREE}/DEPLOYED_SHA" >/dev/null
}

# Record beside the previous tree which environment of the application it runs in.
#
# Arguments:
#   $1  directory of the environment
name_previous_environment() {
  basename -- "$1" | run_as_app tee "${PREVIOUS_TREE}/.environment" >/dev/null
}

# Put the staged tree and the environment built for it in place. The old environment keeps its
# content under the name of its Python version, and the previous tree learns that name.
switch_environment() {
  sync_tree "${STAGED_TREE}" "${APP_DIR}"
  if [ ! -L "${VENV}" ]; then run_as_app mv -T -- "${VENV}" "${KEPT_ENVIRONMENT}"; fi
  if [[ "$(cat "${PREVIOUS_TREE}/.environment" 2>/dev/null || true)" == "$(basename -- "${VENV}")" ]]; then
    name_previous_environment "${KEPT_ENVIRONMENT}"
  fi
  run_as_app ln -sfT -- "$(basename -- "${ENVIRONMENT}")" "${VENV}"
  run_as_app env --chdir="${APP_DIR}" PIP_NO_INDEX=1 PIP_FIND_LINKS="${BUILD_TOOLS}" \
    "${VENV}/bin/pip" install --no-deps -e . --quiet
  run_as_app rm -rf -- "${BUILD_TOOLS:?}"
}

main "$@"
