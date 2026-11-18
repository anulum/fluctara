# shellcheck shell=bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Literal systemd EnvironmentFile loader for the deploy scripts
# Sourced by deploy/update.sh and deploy/setup.sh from the verified release tree.

# Export every KEY=VALUE line of a systemd EnvironmentFile, the way systemd reads it.
#
# systemd reads the lines LITERALLY, so credential values may contain $ ! ` * ~ and
# every other shell metacharacter. `source` would expand those (aborting under
# set -u, or silently mutating a password). Comment and blank lines are skipped, a
# malformed key is reported and skipped, and one level of matching surrounding
# quotes is stripped, as systemd does. The caller passes the environment on to the
# app user with runuser, which keeps it (runuser without --login preserves
# everything except HOME/SHELL/USER/LOGNAME).
#
# Arguments:
#   $1  path of the environment file (root-only readable on the host)
load_systemd_env_file() {
  local env_line env_key env_value
  while IFS= read -r env_line; do
    [[ "${env_line}" =~ ^[[:space:]]*(#|$) ]] && continue
    env_key="${env_line%%=*}"
    env_value="${env_line#*=}"
    if ! [[ "${env_key}" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; then
      echo "WARNING: skipping malformed env line (key ${env_key@Q})" >&2
      continue
    fi
    if [[ "${env_value}" == \"*\" && ${#env_value} -ge 2 ]]; then
      env_value="${env_value:1:${#env_value}-2}"
    elif [[ "${env_value}" == \'*\' && ${#env_value} -ge 2 ]]; then
      env_value="${env_value:1:${#env_value}-2}"
    fi
    export "${env_key}=${env_value}"
  done < "$1"
}
