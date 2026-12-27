# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Readiness-bound IMAP intake
"""Exercise the public intake command against a certificate-verified IMAP peer."""

from __future__ import annotations

import json
import socket
import ssl
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from fluctara.cli import main
from fluctara.mail.provider import get_inbound_mail_store, reset_mail_provider
from fluctara.ops.mail_readiness import (
    MailReadinessConfig,
    SocketTlsProbe,
    run_webhouse_mail_readiness,
)
from tests.unit.test_mail_readiness import Resolver

_HOST = "127.0.0.1"
_MESSAGE = (
    b"From: user@example.test\r\nTo: support@example.test\r\nSubject: Help\r\n\r\nQuestion\r\n"
)


class _LocalProbe(SocketTlsProbe):
    """Use a real IMAP handshake and keep unrelated SMTP traffic offline."""

    def smtp_starttls(self, host: str, port: int) -> str:
        """Supply isolated SMTP evidence without sending mail."""
        return f"{host}:{port} offline SMTP fixture"


def _session(peer: ssl.SSLSocket) -> None:
    """Serve one read-only session with a single unseen message."""
    peer.sendall(b"* OK ready\r\n")
    commands = [
        (b"CAPABILITY", b"* CAPABILITY IMAP4rev1\r\n"),
        (b"LOGIN", b""),
        (b"EXAMINE INBOX", b"* 1 EXISTS\r\n* OK [UIDVALIDITY 42] valid\r\n"),
        (b"UID SEARCH ALL", b"* SEARCH 7\r\n"),
        (b"UID FETCH 7 (RFC822.SIZE)", b"* 1 FETCH (RFC822.SIZE %d)\r\n" % len(_MESSAGE)),
        (
            b"UID FETCH 7 (BODY.PEEK[])",
            b"* 1 FETCH (BODY[] {%d}\r\n" % len(_MESSAGE) + _MESSAGE + b")\r\n",
        ),
        (b"LOGOUT", b"* BYE closing\r\n"),
    ]
    with peer.makefile("rb") as reader:
        for expected, data in commands:
            tag, command = reader.readline().rstrip().split(b" ", 1)
            if command == b"CAPABILITY" and expected != command:
                peer.sendall(b"* CAPABILITY IMAP4rev1\r\n" + tag + b" OK complete\r\n")
                tag, command = reader.readline().rstrip().split(b" ", 1)
            assert command.startswith(expected)
            peer.sendall(data + tag + b" OK complete\r\n")


def _serve(listener: socket.socket, context: ssl.SSLContext) -> None:
    """Accept a readiness probe and then the authenticated intake."""
    for polling in (False, True):
        conn, _ = listener.accept()
        with conn:
            conn.settimeout(120)
            with context.wrap_socket(conn, server_side=True) as peer:
                if polling:
                    _session(peer)


def _server_context(directory: Path, monkeypatch: pytest.MonkeyPatch) -> ssl.SSLContext:
    """Trust a temporary certificate only for this loopback test."""
    key, cert = directory / "key.pem", directory / "cert.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
            "-addext",
            f"subjectAltName=IP:{_HOST}",
            "-keyout",
            str(key),
            "-out",
            str(cert),
        ],
        check=True,
        capture_output=True,
        timeout=120,
    )
    monkeypatch.setenv("SSL_CERT_FILE", str(cert))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    return context


@pytest.fixture
def intake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate SQLite and use disposable credentials for the support role."""
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(tmp_path / "mail.db"))
    monkeypatch.setenv("FLUCTARA_IMAP_ALLOW_REAL_POLL", "true")
    monkeypatch.setenv("FLUCTARA_IMAP_SUPPORT_USERNAME", "local")
    monkeypatch.setenv("FLUCTARA_IMAP_SUPPORT_PASSWORD", "example")
    monkeypatch.delenv("FLUCTARA_IMAP_HOST", raising=False)
    monkeypatch.delenv("FLUCTARA_IMAP_PORT", raising=False)
    return tmp_path / "readiness.json"


def test_verified_imap_intake(
    intake: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Read the probed mailbox without marking mail as seen and store its event."""
    context = _server_context(intake.parent, monkeypatch)
    reset_mail_provider(close_store=True)
    try:
        with socket.create_server((_HOST, 0)) as listener, ThreadPoolExecutor(1) as pool:
            listener.settimeout(120)
            port = listener.getsockname()[1]
            server = pool.submit(_serve, listener, context)
            report = run_webhouse_mail_readiness(
                MailReadinessConfig(imap_host=_HOST, imap_port=port),
                resolver=Resolver(),
                tls_probe=_LocalProbe(),
            )
            assert report.dns_tls_ready and report.deployment_safe
            intake.write_text(report.to_json(), encoding="utf-8")
            monkeypatch.setenv("FLUCTARA_IMAP_HOST", _HOST)
            monkeypatch.setenv("FLUCTARA_IMAP_PORT", str(port))
            assert (
                main(
                    [
                        "ops",
                        "mail-intake-once",
                        "--role",
                        "support",
                        "--readiness-report",
                        str(intake),
                    ]
                )
                == 0
            )
            server.result(timeout=120)
        assert "Ingested inbound events: 1" in capsys.readouterr().out
        (event,) = get_inbound_mail_store().list_events()
        assert event["mailbox_role"] == "support"
        assert event["provider_message_id"] == "imap:42:7"
    finally:
        reset_mail_provider(close_store=True)


@pytest.mark.parametrize(
    ("patch", "reason"),
    [
        ({"imap_host": None}, "IMAP host"),
        ({"imap_host": "other.example.test"}, "IMAP host"),
        ({"imap_port": 1993}, "IMAP port"),
        ({"imap_port": True}, "IMAP port"),
        ({"imap_port": 0}, "IMAP port"),
        ({"deployment_safe": "false"}, "does not permit"),
        ({"dns_tls_ready": 1}, "does not permit"),
    ],
)
def test_intake_rejects_unbound_report(
    intake: Path, patch: dict[str, object], reason: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Do not redirect credentials or accept truthy strings as approval."""
    payload: dict[str, object] = dict(
        deployment_safe=True, dns_tls_ready=True, imap_host="mail.webhouse.sk", imap_port=993
    )
    payload.update(patch)
    intake.write_text(
        json.dumps({k: v for k, v in payload.items() if v is not None}), encoding="utf-8"
    )
    assert (
        main(["ops", "mail-intake-once", "--role", "support", "--readiness-report", str(intake)])
        == 1
    )
    assert reason in capsys.readouterr().err
