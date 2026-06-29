#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real Mail Send Enablement Gate
#
# Verifies the WebHouse mail real-send readiness gate and, only with --apply,
# flips the production environment file to SMTP. It NEVER sends a live email and
# refuses to run until the required evidence files exist. The controlled
# seed-send (the one action that produces real network traffic) is performed
# manually by an operator, captured into the seed-evidence file, and only then
# consumed here as proof.
set -euo pipefail

usage() {
    cat <<'USAGE'
Usage: enable_real_mail_send.sh \
    --seed-evidence PATH \
    --role-mailbox-inventory PATH \
    --legal-review PATH \
    [--env-file /etc/fluctara/fluctara.env] \
    [--report PATH] \
    [--apply]

Without --apply this is a dry run: it only verifies the readiness gate and
prints the result. With --apply it additionally sets FLUCTARA_MAIL_TRANSPORT=smtp
and FLUCTARA_MAIL_ALLOW_REAL_SEND=true in the env file (a backup is written
first). It never sends mail.
USAGE
}

SEED_EVIDENCE=""
ROLE_INVENTORY=""
LEGAL_REVIEW=""
ENV_FILE="/etc/fluctara/fluctara.env"
REPORT="/var/backups/fluctara/evidence/mail-readiness.json"
APPLY="false"

while [ "$#" -gt 0 ]; do
    case "$1" in
        --seed-evidence) SEED_EVIDENCE="$2"; shift 2 ;;
        --role-mailbox-inventory) ROLE_INVENTORY="$2"; shift 2 ;;
        --legal-review) LEGAL_REVIEW="$2"; shift 2 ;;
        --env-file) ENV_FILE="$2"; shift 2 ;;
        --report) REPORT="$2"; shift 2 ;;
        --apply) APPLY="true"; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Unknown argument: $1" >&2; usage; exit 2 ;;
    esac
done

for pair in "seed-evidence:${SEED_EVIDENCE}" "role-mailbox-inventory:${ROLE_INVENTORY}" "legal-review:${LEGAL_REVIEW}"; do
    name="${pair%%:*}"
    path="${pair#*:}"
    if [ -z "${path}" ]; then
        echo "Missing required --${name}" >&2
        usage
        exit 2
    fi
    if [ ! -s "${path}" ]; then
        echo "Evidence file for --${name} is missing or empty: ${path}" >&2
        exit 1
    fi
done

FLUCTARA="${FLUCTARA_BIN:-fluctara}"
mkdir -p "$(dirname "${REPORT}")"

echo "Verifying mail real-send readiness gate (no mail is sent) ..."
FLUCTARA_MAIL_ALLOW_REAL_SEND=true "${FLUCTARA}" ops mail-readiness \
    --seed-evidence "${SEED_EVIDENCE}" \
    --role-mailbox-inventory "${ROLE_INVENTORY}" \
    --legal-review "${LEGAL_REVIEW}" \
    --require-real-send-ready \
    --output "${REPORT}" \
    --json

if ! grep -q '"real_send_ready": true' "${REPORT}"; then
    echo "Readiness gate did not reach real_send_ready=true; refusing to enable." >&2
    exit 1
fi
echo "Readiness gate passed: ${REPORT}"

if [ "${APPLY}" != "true" ]; then
    echo "Dry run complete. Re-run with --apply to flip ${ENV_FILE} to SMTP."
    exit 0
fi

if [ ! -w "${ENV_FILE}" ]; then
    echo "Env file is not writable: ${ENV_FILE} (run as root)" >&2
    exit 1
fi

BACKUP="${ENV_FILE}.bak.$(date +%Y%m%dT%H%M%S)"
cp -p "${ENV_FILE}" "${BACKUP}"
echo "Backed up env file to ${BACKUP}"

set_env_var() {
    local key="$1" value="$2"
    if grep -q "^${key}=" "${ENV_FILE}"; then
        sed -i "s|^${key}=.*|${key}=${value}|" "${ENV_FILE}"
    else
        printf '%s=%s\n' "${key}" "${value}" >> "${ENV_FILE}"
    fi
}

set_env_var "FLUCTARA_MAIL_TRANSPORT" "smtp"
set_env_var "FLUCTARA_MAIL_ALLOW_REAL_SEND" "true"
set_env_var "FLUCTARA_MAIL_READINESS_REPORT_PATH" "${REPORT}"

echo "Enabled SMTP real send in ${ENV_FILE}."
echo "Restart the service to pick up the change: systemctl restart fluctara"
