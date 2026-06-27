# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mail Readiness CLI Tests
"""Integration tests for the mail provider readiness CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fluctara.cli import main


class CliResolver:
    """Deterministic resolver used by the CLI integration test."""

    def mx_records(self, domain: str) -> tuple[str, ...]:
        """Return provider MX records for the requested domain."""
        assert domain == "fluctara.com"
        return ("mx1.webhouse.sk", "mx2.webhouse.sk")

    def txt_records(self, name: str) -> tuple[str, ...]:
        """Return provider TXT records for the requested name."""
        records = {
            "fluctara.com": ("v=spf1 a mx include:_spf.webhouse.sk -all",),
            "_dmarc.fluctara.com": ("v=DMARC1; p=reject",),
            "webhouse._domainkey.fluctara.com": ("v=DKIM1; h=sha256; k=rsa; p=redacted",),
        }
        return records.get(name, ())


class CliProbe:
    """Deterministic TLS probe used by the CLI integration test."""

    def smtp_starttls(self, host: str, port: int) -> str:
        """Return SMTP TLS evidence."""
        return f"{host}:{port} TLSv1.3"

    def imap_tls(self, host: str, port: int) -> str:
        """Return IMAP TLS evidence."""
        return f"{host}:{port} TLSv1.3"


def test_mail_readiness_cli_renders_json_for_dns_tls_safe_state(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The CLI exercises the readiness gate without sending mail."""
    from fluctara.ops import mail_readiness

    monkeypatch.setattr(mail_readiness, "DigDnsResolver", CliResolver)
    monkeypatch.setattr(mail_readiness, "SocketTlsProbe", CliProbe)
    monkeypatch.delenv("FLUCTARA_MAIL_ALLOW_REAL_SEND", raising=False)

    ret = main(["ops", "mail-readiness", "--json"])

    assert ret == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["deployment_safe"] is True
    assert payload["dns_tls_ready"] is True
    assert payload["real_send_ready"] is False
    assert {check["name"] for check in payload["checks"]} >= {
        "mx",
        "spf",
        "dmarc",
        "dkim",
        "smtp_starttls",
        "imap_tls",
    }


def test_mail_readiness_cli_fails_real_send_until_seed_evidence(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The CLI fails closed when production real-send is enabled prematurely."""
    from fluctara.ops import mail_readiness

    monkeypatch.setattr(mail_readiness, "DigDnsResolver", CliResolver)
    monkeypatch.setattr(mail_readiness, "SocketTlsProbe", CliProbe)
    monkeypatch.setenv("FLUCTARA_MAIL_ALLOW_REAL_SEND", "true")

    ret = main(["ops", "mail-readiness"])

    assert ret == 1
    output = capsys.readouterr().out
    assert "deployment_safe=false" in output
    assert "enabled without seed evidence" in output


def test_mail_readiness_cli_accepts_seed_evidence_for_real_send(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The CLI can be used as a production gate after seed evidence is captured."""
    from fluctara.ops import mail_readiness

    monkeypatch.setattr(mail_readiness, "DigDnsResolver", CliResolver)
    monkeypatch.setattr(mail_readiness, "SocketTlsProbe", CliProbe)
    monkeypatch.setenv("FLUCTARA_MAIL_ALLOW_REAL_SEND", "true")
    evidence = tmp_path / "seed.txt"
    evidence.write_text(
        "Message-ID: <seed@fluctara.com>\n"
        "Authentication-Results: mx.example; dkim=pass; spf=pass; dmarc=pass\n",
        encoding="utf-8",
    )

    ret = main(["ops", "mail-readiness", "--seed-evidence", str(evidence)])

    assert ret == 0
