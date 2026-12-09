# shellcheck shell=bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — systemd units for the daily consent-proof retention sweep
#
# Sourced by deploy/setup.sh (fresh host) and deploy/update.sh (existing host), so both
# install the same units. An erasure keeps a minimised proof of each consent decision for
# three years (RET-CONSENT-PROOF); the service deletes the proofs whose period has ended
# from the rights journal and prints only the count.

# Write the retention service and its daily timer.
#
# Arguments:
#   $1  systemd unit directory
#   $2  application directory (holds .venv)
#   $3  environment file
#   $4  data directory (the SQLite stores, the rights journal among them)
write_consent_proof_units() {
  cat > "$1/fluctara-consent-proof-retention.service" <<CONSENTPROOFSVCEOF
[Unit]
Description=Fluctara consent-proof retention sweep (three years after an erasure)
After=network.target fluctara.service

[Service]
Type=oneshot
User=${APP_USER}
Group=${APP_USER}
WorkingDirectory=$2
EnvironmentFile=$3
ExecStart=$2/.venv/bin/fluctara ops consent-proof-retention
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadOnlyPaths=$2
ReadWritePaths=$4
CONSENTPROOFSVCEOF

  cat > "$1/fluctara-consent-proof-retention.timer" <<CONSENTPROOFTIMEREOF
[Unit]
Description=Delete Fluctara consent proofs past their retention once a day

[Timer]
OnCalendar=*-*-* 00:45:00 UTC
Persistent=true
AccuracySec=1min

[Install]
WantedBy=timers.target
CONSENTPROOFTIMEREOF
}
