#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Backend release from the canonical checkout to the production host
# Stages the exact tree of a published commit on the host, proves it byte for byte against a manifest
# made from the same Git object, then runs the staged deploy/update.sh of that commit on the host as a
# transient systemd unit, so the apply keeps running if this client disconnects.
# Requires FLUCTARA_RELEASE_SHA: the full commit ID that origin/main points to and whose hosted CI is
# green (this script checks the published tip, not CI). FLUCTARA_STAGE_ONLY=1 stops after staging,
# which a first provisioning with deploy/setup.sh needs. See deploy/README.md.
set -euo pipefail

main() {
  local release_sha="${FLUCTARA_RELEASE_SHA:-}"
  if [[ ! "${release_sha}" =~ ^[0-9a-f]{40}$ ]]; then
    echo "ABORT: FLUCTARA_RELEASE_SHA must be a full lowercase 40-character commit SHA." >&2
    return 1
  fi
  local host="${FLUCTARA_DEPLOY_HOST:-root@62.83.128.131}"
  local ssh_key="${FLUCTARA_SSH_KEY:-${HOME}/.ssh/anulum_netcup_vps1000_ed25519}"
  local stage_root="${FLUCTARA_RELEASE_STAGE_ROOT:-/opt/fluctara/releases}"
  local stage="${stage_root}/${release_sha}"
  SSH=(ssh -i "${ssh_key}" -o BatchMode=yes -o ConnectTimeout=15 "${host}")

  cd "$(dirname "$0")/.."
  if ! git cat-file -e "${release_sha}^{commit}" 2>/dev/null; then
    echo "ABORT: ${release_sha} is not a commit in this repository." >&2
    return 1
  fi
  local remote_sha
  remote_sha="$(git ls-remote --exit-code origin refs/heads/main | awk '{print $1}')"
  if [[ "${remote_sha}" != "${release_sha}" ]]; then
    echo "ABORT: origin/main (${remote_sha:0:12}) is not FLUCTARA_RELEASE_SHA; publish the release first." >&2
    return 1
  fi

  WORK="$(mktemp -d)"
  trap 'rm -rf -- "${WORK:?}"' EXIT
  mkdir "${WORK}/tree"
  git archive "${release_sha}" | tar -x -C "${WORK}/tree"
  (cd "${WORK}/tree" && find . -type f -print0 | sort -z | xargs -0 -r sha256sum) > "${WORK}/manifest"
  echo "==> Release ${release_sha:0:12}: $(wc -l < "${WORK}/manifest") files"

  local stage_q root_q
  printf -v stage_q '%q' "${stage}"
  printf -v root_q '%q' "${stage_root}"
  echo "==> Stage the tree on ${host}"
  "${SSH[@]}" "install -d -m 0755 ${root_q} && rm -rf -- ${stage_q} ${stage_q}.sha256 && install -d -m 0755 ${stage_q}"
  git archive "${release_sha}" | "${SSH[@]}" "tar -x --no-same-owner -C ${stage_q}"
  "${SSH[@]}" "cat > ${stage_q}.sha256" < "${WORK}/manifest"
  if ! diff -q "${WORK}/manifest" <(
    "${SSH[@]}" "cd ${stage_q} && find . -type f -print0 | sort -z | xargs -0 -r sha256sum"
  ) >/dev/null; then
    echo "ABORT: the staged tree on the host differs from the release manifest." >&2
    return 1
  fi
  echo "    staged and verified: ${stage}"

  if [[ "${FLUCTARA_STAGE_ONLY:-0}" == "1" ]]; then
    echo "==> Staged only (FLUCTARA_STAGE_ONLY=1); run deploy/setup.sh from ${stage} on the host."
    return 0
  fi

  # The staged tree was proven equal to the commit, so its deploy/update.sh is the committed one and an
  # edited working copy cannot reach the host. The unit runs on the host, independent of this client.
  local unit unit_q description_q
  unit="fluctara-release-${release_sha:0:12}-$(date -u +%Y%m%dT%H%M%SZ)"
  printf -v unit_q '%q' "${unit}"
  printf -v description_q '%q' "FLUCTARA release ${release_sha:0:12}"
  echo "==> Apply with the staged deploy/update.sh as host unit ${unit}"
  echo "    It keeps running if this client disconnects; follow it with: journalctl -u ${unit} -f"
  local start="systemd-run --quiet --unit=${unit_q} --description=${description_q}"
  start+=" -p RemainAfterExit=yes -p Environment=HOME=/root"
  start+=" -p Environment=FLUCTARA_RELEASE_SHA=${release_sha} -p Environment=FLUCTARA_STAGED_TREE=${stage_q}"
  start+=" /bin/bash ${stage_q}/deploy/update.sh"
  "${SSH[@]}" "${start}"

  local poll="${FLUCTARA_APPLY_POLL_SECONDS:-5}" limit="${FLUCTARA_APPLY_TIMEOUT_SECONDS:-3600}"
  local waited=0 state
  while :; do
    # A failed poll (network) is not a failed release: the unit keeps running, so poll again.
    if ! state="$("${SSH[@]}" "systemctl show -p SubState --value ${unit_q}")"; then
      state="unreachable"
    fi
    case "${state}" in
      exited | failed | dead) break ;;
    esac
    if ((waited >= limit)); then
      echo "ABORT: ${unit} is still ${state} after ${limit} s; it keeps running on the host." >&2
      echo "       Follow it with: journalctl -u ${unit} -f" >&2
      return 1
    fi
    sleep "${poll}"
    waited=$((waited + poll))
  done

  "${SSH[@]}" "journalctl -u ${unit_q} -o cat --no-pager | grep -v '^pam_unix(runuser:session)' || true"
  local status
  status="$("${SSH[@]}" "systemctl show -p ExecMainStatus --value ${unit_q}")"
  "${SSH[@]}" "systemctl stop ${unit_q}; systemctl reset-failed ${unit_q} 2>/dev/null || true" || true
  if [[ "${state}" != "exited" || "${status}" != "0" ]]; then
    echo "ABORT: ${unit} ended ${state} with status ${status:-unknown}; see journalctl -u ${unit}." >&2
    return 1
  fi
  echo "==> ${unit} finished successfully"
}

main "$@"
