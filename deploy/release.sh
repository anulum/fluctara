#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Backend release from the canonical checkout to the production host
# Stages the exact tree of a published commit on the host, proves it byte for byte against a manifest
# made from the same Git object, then runs the deploy/update.sh of that commit on the host.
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

  echo "==> Apply with deploy/update.sh from the release commit"
  git show "${release_sha}:deploy/update.sh" \
    | "${SSH[@]}" "FLUCTARA_RELEASE_SHA=${release_sha} FLUCTARA_STAGED_TREE=${stage_q} bash -s"
}

main "$@"
