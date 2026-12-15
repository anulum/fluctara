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
import socket
import ssl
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


def test_mail_readiness_cli_writes_complete_gate_report(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The CLI writes the operator evidence JSON required by deploy gates."""
    from fluctara.ops import mail_readiness

    monkeypatch.setattr(mail_readiness, "DigDnsResolver", CliResolver)
    monkeypatch.setattr(mail_readiness, "SocketTlsProbe", CliProbe)
    monkeypatch.delenv("FLUCTARA_MAIL_ALLOW_REAL_SEND", raising=False)
    output = tmp_path / "evidence" / "mail-readiness.json"

    ret = main(["ops", "mail-readiness", "--output", str(output), "--json"])

    assert ret == 0
    assert "mail-readiness.json" in capsys.readouterr().out
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["deployment_safe"] is True
    assert {check["name"] for check in payload["checks"]} >= {
        "mx",
        "spf",
        "dkim",
        "dmarc",
        "smtp_starttls",
        "imap_tls",
        "role_mailboxes",
        "legal_review",
        "seed_evidence",
        "real_send_flag",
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
    role_inventory = tmp_path / "role-mailboxes.json"
    role_inventory.write_text('{"support":"ready","bounces":"ready"}', encoding="utf-8")
    legal_review = tmp_path / "legal-review.md"
    legal_review.write_text("draft reviewed for controlled activation gate", encoding="utf-8")

    ret = main(
        [
            "ops",
            "mail-readiness",
            "--seed-evidence",
            str(evidence),
            "--role-mailbox-inventory",
            str(role_inventory),
            "--legal-review",
            str(legal_review),
        ]
    )

    assert ret == 0


def test_socket_tls_probe_accepts_single_chunk_smtp_ehlo_multiline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """WebHouse may return the complete multiline EHLO response in one recv."""
    from fluctara.ops.mail_readiness import SocketTlsProbe

    class FakeSocket:
        def __init__(self) -> None:
            self.responses = iter(
                (
                    b"220 mail.webhouse.sk ESMTP ready\r\n",
                    (
                        b"250-mail.webhouse.sk\r\n"
                        b"250-PIPELINING\r\n"
                        b"250-STARTTLS\r\n"
                        b"250 AUTH PLAIN LOGIN\r\n"
                    ),
                    b"220 Ready to start TLS\r\n",
                )
            )
            self.sent: list[bytes] = []

        def __enter__(self) -> FakeSocket:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def recv(self, _size: int) -> bytes:
            try:
                return next(self.responses)
            except StopIteration as exc:
                raise TimeoutError("unexpected extra recv") from exc

        def sendall(self, data: bytes) -> None:
            self.sent.append(data)

    class FakeTlsSocket:
        def __enter__(self) -> FakeTlsSocket:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def version(self) -> str:
            return "TLSv1.3"

        def cipher(self) -> tuple[str, str, int]:
            return ("TLS_AES_256_GCM_SHA384", "TLSv1.3", 256)

    class FakeContext:
        def wrap_socket(self, raw: FakeSocket, *, server_hostname: str) -> FakeTlsSocket:
            assert server_hostname == "mail.webhouse.sk"
            assert raw.sent == [
                b"EHLO probe.fluctara.test\r\n",
                b"STARTTLS\r\n",
            ]
            return FakeTlsSocket()

    fake_socket = FakeSocket()

    def fake_connection(
        address: tuple[str, int],
        timeout: float,
    ) -> FakeSocket:
        assert address == ("mail.webhouse.sk", 587)
        assert timeout == 10.0
        return fake_socket

    monkeypatch.setattr(socket, "create_connection", fake_connection)
    monkeypatch.setattr(ssl, "create_default_context", lambda: FakeContext())
    # The runner's resolver may answer getfqdn() with the short or the full name on
    # successive calls; a fixed name keeps the expected EHLO exact.
    monkeypatch.setattr(socket, "getfqdn", lambda: "probe.fluctara.test")

    evidence = SocketTlsProbe().smtp_starttls("mail.webhouse.sk", 587)

    assert evidence == "TLSv1.3 TLS_AES_256_GCM_SHA384"
