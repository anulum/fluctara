# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The production CPython and a Python environment that runs on it
# shellcheck shell=bash
#
# Sourced by deploy/setup.sh (fresh host) and deploy/update.sh (move to a newer Python). Both
# define run_as_app, APP_USER and APP_HOME.

# The production interpreter: the floor in pyproject.toml, at the patch level CI runs.
# uv installs it from the hash-locked deploy/requirements-uv.txt; Ubuntu 24.04 ships no
# python3.14, and uv checks every interpreter download against its published digest.
PRODUCTION_PYTHON="3.14.11"

# Create an empty Python environment with pip and the pinned extension builder. An environment
# that an interrupted attempt left at the same place is replaced.
#
# The interpreter goes beside the application and not into the user's home: the systemd units
# hide /home from the service (ProtectHome=true), so an interpreter there could not start.
#
# Arguments:
#   $1  directory of the environment
#   $2  application directory
#   $3  release tree with deploy/requirements-uv.txt
create_python_environment() {
  local python_dir uv_env="${APP_HOME}/.local/share/fluctara-uv"
  python_dir="$(dirname -- "$2")/python"
  install -d -o "${APP_USER}" -g "${APP_USER}" -m 0755 "${python_dir}"
  if [[ ! -x "${uv_env}/bin/pip" ]]; then
    run_as_app python3 -m venv "${uv_env}"
  fi
  run_as_app "${uv_env}/bin/pip" install --quiet --require-hashes -r "$3/deploy/requirements-uv.txt"
  run_as_app env UV_PYTHON_INSTALL_DIR="${python_dir}" "${uv_env}/bin/uv" python install "${PRODUCTION_PYTHON}"
  run_as_app env UV_PYTHON_INSTALL_DIR="${python_dir}" "${uv_env}/bin/uv" venv --seed --clear \
    --managed-python --python "${PRODUCTION_PYTHON}" "$1"
  run_as_app "$1/bin/pip" install --quiet maturin==1.17.1
}
