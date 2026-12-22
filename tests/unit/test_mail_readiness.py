# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mail Readiness Tests
"""Unit tests for provider mail-readiness gates."""

from __future__ import annotations

import socket
import ssl
import struct
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Self

import pytest

from fluctara.ops import mail_readiness
from fluctara.ops.mail_readiness import (
    DigDnsResolver,
    MailReadinessCheck,
    MailReadinessConfig,
    MailReadinessError,
    MailReadinessReport,
    SocketTlsProbe,
    run_webhouse_mail_readiness,
)


class Resolver:
    """Deterministic DNS evidence adapter for readiness tests."""

    def __init__(
        self,
        *,
        mx: tuple[str, ...] = (
            "mx1.webhouse.sk",
            "mx2.webhouse.sk",
            "mx3.webhouse.sk",
        ),
        spf: str = "v=spf1 a mx include:_spf.webhouse.sk -all",
        dmarc: str = "v=DMARC1; p=reject",
        dkim: str = "v=DKIM1; h=sha256; k=rsa; p=redacted",
    ) -> None:
        self._mx = mx
        self._records = {
            "fluctara.com": (spf,),
            "_dmarc.fluctara.com": (dmarc,),
            "webhouse._domainkey.fluctara.com": (dkim,),
        }

    def mx_records(self, domain: str) -> tuple[str, ...]:
        """Return deterministic MX records."""
        if domain != "fluctara.com":
            raise MailReadinessError(f"unexpected domain: {domain}")
        return self._mx

    def txt_records(self, name: str) -> tuple[str, ...]:
        """Return deterministic TXT records."""
        return self._records.get(name, ())


class Probe:
    """Deterministic TLS evidence adapter for readiness tests."""

    def __init__(self, *, fail_smtp: bool = False, fail_imap: bool = False) -> None:
        self._fail_smtp = fail_smtp
        self._fail_imap = fail_imap

    def smtp_starttls(self, host: str, port: int) -> str:
        """Return SMTP STARTTLS evidence or a probe failure."""
        if self._fail_smtp:
            raise MailReadinessError("certificate verification failed")
        return f"{host}:{port} TLSv1.3"

    def imap_tls(self, host: str, port: int) -> str:
        """Return IMAP TLS evidence or a probe failure."""
        if self._fail_imap:
            raise MailReadinessError("certificate verification failed")
        return f"{host}:{port} TLSv1.3"


class FailingResolver:
    """Resolver that raises on every lookup."""

    def mx_records(self, domain: str) -> tuple[str, ...]:
        """Raise a deterministic MX failure."""
        raise MailReadinessError(f"mx failed for {domain}")

    def txt_records(self, name: str) -> tuple[str, ...]:
        """Raise a deterministic TXT failure."""
        raise MailReadinessError(f"txt failed for {name}")


def test_webhouse_mail_readiness_passes_dns_tls_but_defers_real_send() -> None:
    """DNS/TLS can pass while controlled seed-send evidence remains deferred."""
    report = run_webhouse_mail_readiness(
        MailReadinessConfig(),
        resolver=Resolver(),
        tls_probe=Probe(),
    )

    assert report.deployment_safe is True
    assert report.dns_tls_ready is True
    assert report.real_send_ready is False
    assert {check.name for check in report.checks} == {
        "mx",
        "spf",
        "dmarc",
        "dkim",
        "smtp_starttls",
        "imap_tls",
        "role_mailboxes",
        "legal_review",
        "seed_evidence",
        "real_send_flag",
    }


def test_webhouse_mail_readiness_requires_provider_mx_records() -> None:
    """Non-provider MX records fail the deployment gate."""
    report = run_webhouse_mail_readiness(
        MailReadinessConfig(),
        resolver=Resolver(mx=("mx1.example.invalid",)),
        tls_probe=Probe(),
    )

    assert report.deployment_safe is False
    assert report.dns_tls_ready is False
    assert _check(report, "mx").summary == "MX records drifted"


def test_webhouse_mail_readiness_rejects_permissive_spf() -> None:
    """Permissive SPF records are not acceptable for production mail."""
    report = run_webhouse_mail_readiness(
        MailReadinessConfig(),
        resolver=Resolver(spf="v=spf1 a mx include:_spf.webhouse.sk +all"),
        tls_probe=Probe(),
    )

    assert report.deployment_safe is False
    assert _check(report, "spf").summary == "SPF is missing or weak"


def test_webhouse_mail_readiness_requires_enforcing_dmarc() -> None:
    """DMARC must be quarantine or reject before real sends."""
    report = run_webhouse_mail_readiness(
        MailReadinessConfig(),
        resolver=Resolver(dmarc="v=DMARC1; p=none"),
        tls_probe=Probe(),
    )

    assert report.deployment_safe is False
    assert _check(report, "dmarc").summary == "DMARC policy is absent or weak"


def test_webhouse_mail_readiness_requires_tls_for_smtp_and_imap() -> None:
    """TLS probe failures fail the readiness gate."""
    smtp_report = run_webhouse_mail_readiness(
        MailReadinessConfig(),
        resolver=Resolver(),
        tls_probe=Probe(fail_smtp=True),
    )
    imap_report = run_webhouse_mail_readiness(
        MailReadinessConfig(),
        resolver=Resolver(),
        tls_probe=Probe(fail_imap=True),
    )

    assert smtp_report.deployment_safe is False
    assert _check(smtp_report, "smtp_starttls").passed is False
    assert imap_report.deployment_safe is False
    assert _check(imap_report, "imap_tls").passed is False


def test_webhouse_mail_readiness_blocks_real_send_without_seed_evidence() -> None:
    """The real-send flag cannot be enabled before seed-send evidence exists."""
    report = run_webhouse_mail_readiness(
        MailReadinessConfig(allow_real_send=True),
        resolver=Resolver(),
        tls_probe=Probe(),
    )

    assert report.deployment_safe is False
    assert report.real_send_ready is False
    assert _check(report, "real_send_flag").passed is False


def test_webhouse_mail_readiness_accepts_alignment_seed_evidence(tmp_path: Path) -> None:
    """Captured Authentication-Results evidence unlocks real-send readiness."""
    evidence = tmp_path / "seed-message.txt"
    role_inventory = tmp_path / "role-mailboxes.json"
    legal_review = tmp_path / "legal-review.md"
    evidence.write_text(
        "\n".join(
            [
                "Message-ID: <seed@fluctara.com>",
                "Authentication-Results: mx.example;",
                " dkim=pass header.d=fluctara.com;",
                " spf=pass smtp.mailfrom=fluctara.com;",
                " dmarc=pass header.from=fluctara.com",
            ]
        ),
        encoding="utf-8",
    )
    role_inventory.write_text('{"support":"ready","bounces":"ready"}', encoding="utf-8")
    legal_review.write_text("draft reviewed for controlled activation gate", encoding="utf-8")

    report = run_webhouse_mail_readiness(
        MailReadinessConfig(
            allow_real_send=True,
            seed_evidence_path=evidence,
            role_mailbox_inventory_path=role_inventory,
            legal_review_path=legal_review,
        ),
        resolver=Resolver(),
        tls_probe=Probe(),
    )

    assert report.deployment_safe is True
    assert report.real_send_ready is True
    assert _check(report, "seed_evidence").passed is True


def test_webhouse_mail_readiness_requires_complete_seed_evidence(tmp_path: Path) -> None:
    """Seed evidence must prove DMARC and DKIM or SPF alignment."""
    evidence = tmp_path / "seed-message.txt"
    evidence.write_text("Authentication-Results: mx.example; dkim=pass", encoding="utf-8")

    report = run_webhouse_mail_readiness(
        MailReadinessConfig(require_real_send_ready=True, seed_evidence_path=evidence),
        resolver=Resolver(),
        tls_probe=Probe(),
    )

    assert report.deployment_safe is False
    assert _check(report, "seed_evidence").summary == "seed evidence is incomplete"


def test_webhouse_mail_readiness_reports_dns_lookup_failures() -> None:
    """DNS lookup errors are converted into failed readiness checks."""
    report = run_webhouse_mail_readiness(
        MailReadinessConfig(),
        resolver=FailingResolver(),
        tls_probe=Probe(),
    )

    assert _check(report, "mx").summary == "MX lookup failed"
    assert _check(report, "spf").summary == "SPF lookup failed"
    assert _check(report, "dmarc").summary == "DMARC lookup failed"
    assert _check(report, "dkim").summary == "DKIM lookup failed"


def test_webhouse_mail_readiness_reports_missing_dns_records() -> None:
    """Absent MX, SPF, DMARC, and DKIM records fail closed."""
    report = run_webhouse_mail_readiness(
        MailReadinessConfig(),
        resolver=Resolver(mx=(), spf="", dmarc="v=DMARC1", dkim=""),
        tls_probe=Probe(),
    )

    assert _check(report, "mx").evidence == "none"
    assert _check(report, "spf").evidence == "none"
    assert _check(report, "dmarc").summary == "DMARC policy is absent or weak"
    assert _check(report, "dkim").summary == "DKIM selector is missing"


def test_webhouse_mail_readiness_reports_unreadable_seed_evidence(tmp_path: Path) -> None:
    """Missing controlled-send evidence files fail the seed check."""
    report = run_webhouse_mail_readiness(
        MailReadinessConfig(seed_evidence_path=tmp_path / "missing.txt"),
        resolver=Resolver(),
        tls_probe=Probe(),
    )

    assert _check(report, "seed_evidence").summary == "controlled seed evidence cannot be read"
    assert report.deployment_safe is False


def test_report_without_real_send_flag_check_is_not_real_send_enabled() -> None:
    """A malformed report without a real-send flag check is fail-closed for real send."""
    report = MailReadinessReport(checks=(), dns_tls_ready=True, real_send_ready=False)

    assert report.deployment_safe is True


def test_dig_dns_resolver_parses_mx_and_txt_records(monkeypatch: pytest.MonkeyPatch) -> None:
    """The default DNS adapter parses ``dig`` MX and TXT output."""

    def fake_run(
        argv: tuple[str, ...],
        *,
        check: bool,
        capture_output: bool,
        text: bool,
        timeout: float,
    ) -> subprocess.CompletedProcess[str]:
        assert check is False
        assert capture_output is True
        assert text is True
        assert timeout == 15.0
        if argv[2] == "MX":
            stdout = "10 mx1.webhouse.sk.\n10 mx2.webhouse.sk.\n"
        else:
            stdout = '"v=spf1 " "include:_spf.webhouse.sk -all"\nplain-record\n'
        return subprocess.CompletedProcess(argv, 0, stdout=stdout, stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    resolver = DigDnsResolver()

    assert resolver.mx_records("fluctara.com") == ("mx1.webhouse.sk", "mx2.webhouse.sk")
    assert resolver.txt_records("fluctara.com") == (
        "v=spf1 include:_spf.webhouse.sk -all",
        "plain-record",
    )


def test_dig_dns_resolver_wraps_subprocess_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    """The default DNS adapter raises readiness errors for failed ``dig`` calls."""

    def failing_run(
        argv: tuple[str, ...],
        *,
        check: bool,
        capture_output: bool,
        text: bool,
        timeout: float,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 9, stdout="", stderr="dns failed")

    monkeypatch.setattr(subprocess, "run", failing_run)
    with pytest.raises(MailReadinessError, match="dns failed"):
        DigDnsResolver().mx_records("fluctara.com")

    def missing_run(
        argv: tuple[str, ...],
        *,
        check: bool,
        capture_output: bool,
        text: bool,
        timeout: float,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 9, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", missing_run)
    with pytest.raises(MailReadinessError, match="dig exited 9"):
        DigDnsResolver().txt_records("fluctara.com")

    def timeout_run(
        argv: tuple[str, ...],
        *,
        check: bool,
        capture_output: bool,
        text: bool,
        timeout: float,
    ) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(argv, timeout)

    monkeypatch.setattr(subprocess, "run", timeout_run)
    with pytest.raises(MailReadinessError, match="dig failed"):
        DigDnsResolver().mx_records("fluctara.com")


class FakeSocket:
    """Context-managed socket with scripted SMTP responses."""

    def __init__(self, responses: list[bytes]) -> None:
        self.responses = responses
        self.writes: list[bytes] = []

    def __enter__(self) -> Self:
        """Return the fake socket."""
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        """Do not suppress exceptions."""
        return None

    def recv(self, size: int) -> bytes:
        """Return the next scripted response."""
        assert size == 4096
        return self.responses.pop(0) if self.responses else b""

    def sendall(self, payload: bytes) -> None:
        """Record outbound SMTP commands."""
        self.writes.append(payload)


class FakeTlsSocket:
    """Context-managed TLS socket with deterministic version and cipher."""

    def __init__(
        self,
        *,
        cipher: tuple[str, str, int] | None = ("TLS_AES_256_GCM", "TLSv1.3", 256),
    ) -> None:
        self._cipher = cipher

    def __enter__(self) -> Self:
        """Return the fake TLS socket."""
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        """Do not suppress exceptions."""
        return None

    def version(self) -> str:
        """Return a deterministic TLS version."""
        return "TLSv1.3"

    def cipher(self) -> tuple[str, str, int] | None:
        """Return deterministic cipher evidence."""
        return self._cipher


class FakeSslContext:
    """SSL context that records requested hostnames."""

    def __init__(self, tls_socket: FakeTlsSocket) -> None:
        self.tls_socket = tls_socket
        self.hostnames: list[str] = []

    def wrap_socket(self, raw: FakeSocket, *, server_hostname: str) -> FakeTlsSocket:
        """Return the configured fake TLS socket."""
        self.hostnames.append(server_hostname)
        return self.tls_socket


def test_socket_tls_probe_verifies_smtp_starttls_and_imap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The default TLS adapter performs SMTP STARTTLS and IMAP TLS handshakes."""
    smtp_socket = FakeSocket(
        [
            b"220 mail ready\r\n",
            b"250-mail.webhouse.sk\r\n",
            b"250 STARTTLS\r\n",
            b"220 go ahead\r\n",
        ]
    )
    imap_socket = FakeSocket([])
    sockets = [smtp_socket, imap_socket]
    context = FakeSslContext(FakeTlsSocket())

    monkeypatch.setattr(socket_module(), "getfqdn", lambda: "fluctara.local")
    monkeypatch.setattr(
        socket_module(),
        "create_connection",
        lambda address, timeout: sockets.pop(0),
    )
    monkeypatch.setattr(ssl, "create_default_context", lambda: context)

    probe = SocketTlsProbe()

    assert probe.smtp_starttls("mail.webhouse.sk", 587) == "TLSv1.3 TLS_AES_256_GCM"
    assert smtp_socket.writes == [b"EHLO fluctara.local\r\n", b"STARTTLS\r\n"]
    assert probe.imap_tls("mail.webhouse.sk", 993) == "TLSv1.3 TLS_AES_256_GCM"
    assert context.hostnames == ["mail.webhouse.sk", "mail.webhouse.sk"]


def test_socket_tls_probe_fails_when_starttls_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SMTP STARTTLS refusal fails closed."""
    smtp_socket = FakeSocket(
        [
            b"220 mail ready\r\n",
            b"250 mail.webhouse.sk\r\n",
            b"454 tls unavailable\r\n",
        ]
    )
    monkeypatch.setattr(socket_module(), "create_connection", lambda address, timeout: smtp_socket)
    monkeypatch.setattr(
        ssl,
        "create_default_context",
        lambda: FakeSslContext(FakeTlsSocket()),
    )

    with pytest.raises(MailReadinessError, match="SMTP STARTTLS refused"):
        SocketTlsProbe().smtp_starttls("mail.webhouse.sk", 587)


def test_socket_tls_probe_fails_when_smtp_closes_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An empty SMTP response is treated as a readiness failure."""
    smtp_socket = FakeSocket([b""])
    monkeypatch.setattr(socket_module(), "create_connection", lambda address, timeout: smtp_socket)
    monkeypatch.setattr(
        ssl,
        "create_default_context",
        lambda: FakeSslContext(FakeTlsSocket()),
    )

    with pytest.raises(MailReadinessError, match="closed the connection"):
        SocketTlsProbe().smtp_starttls("mail.webhouse.sk", 587)


def test_socket_tls_probe_reports_unknown_cipher(monkeypatch: pytest.MonkeyPatch) -> None:
    """TLS probes still produce evidence when cipher details are unavailable."""
    imap_socket = FakeSocket([])
    monkeypatch.setattr(socket_module(), "create_connection", lambda address, timeout: imap_socket)
    monkeypatch.setattr(
        ssl,
        "create_default_context",
        lambda: FakeSslContext(FakeTlsSocket(cipher=None)),
    )

    assert SocketTlsProbe().imap_tls("mail.webhouse.sk", 993) == "TLSv1.3 unknown"


def socket_module() -> object:
    """Return the socket module object used by the production adapter."""
    return socket


def _check(report: MailReadinessReport, name: str) -> MailReadinessCheck:
    for check in report.checks:
        if check.name == name:
            return check
    raise AssertionError(name)


def _run_loopback_peer(
    handler: Callable[[socket.socket], None],
) -> tuple[int, threading.Thread, socket.socket]:
    """Start a one-shot loopback TCP listener and return its port, thread and socket."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = int(listener.getsockname()[1])

    def _serve() -> None:
        try:
            conn, _ = listener.accept()
        except OSError:
            return
        with conn:
            handler(conn)

    thread = threading.Thread(target=_serve, daemon=True)
    thread.start()
    return port, thread, listener


def test_unreadable_role_mailbox_inventory_and_real_loopback_smtp_errors(
    tmp_path: Path,
) -> None:
    """Missing role inventory, blank multiline chunks, TCP reset and timeout fail closed."""
    for bad_timeout in (0.0, -1.0, float("nan"), float("inf"), True):
        with pytest.raises(ValueError, match="positive finite"):
            SocketTlsProbe(timeout_s=bad_timeout)

    report = run_webhouse_mail_readiness(
        MailReadinessConfig(role_mailbox_inventory_path=tmp_path / "missing-roles.txt"),
        resolver=Resolver(),
        tls_probe=Probe(),
    )
    role_check = _check(report, "role_mailboxes")
    assert role_check.passed is False
    assert "evidence cannot be read" in role_check.summary

    # 1. Blank multiline chunk ("\r\n") before the final 250 line exercises _smtp_response_complete.
    def _blank_then_refuse(conn: socket.socket) -> None:
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        conn.sendall(b"220 ready\r\n")
        conn.recv(4096)
        conn.sendall(b"\r\n")
        time.sleep(0.02)
        conn.sendall(b"250 STARTTLS\r\n")
        conn.recv(4096)
        conn.sendall(b"454 unavailable\r\n")

    port, thread, listener = _run_loopback_peer(_blank_then_refuse)
    try:
        with pytest.raises(MailReadinessError, match="SMTP STARTTLS refused"):
            SocketTlsProbe().smtp_starttls("127.0.0.1", port)
    finally:
        thread.join(timeout=2.0)
        listener.close()

    # 2. Abrupt TCP RST triggers OSError on recv.
    def _abort_with_rst(conn: socket.socket) -> None:
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))

    port, thread, listener = _run_loopback_peer(_abort_with_rst)
    try:
        # The reset can land on the connect, on the greeting read or on the first write.
        with pytest.raises(
            MailReadinessError,
            match=r"SMTP (socket (read|write)|connection to 127\.0\.0\.1:\d+) failed",
        ):
            SocketTlsProbe().smtp_starttls("127.0.0.1", port)
    finally:
        thread.join(timeout=2.0)
        listener.close()

    # 3. Silent loopback peer triggers a kernel TimeoutError using SocketTlsProbe(timeout_s=0.05).
    release = threading.Event()

    def _silent_peer(_conn: socket.socket) -> None:
        release.wait(timeout=2.0)

    port, thread, listener = _run_loopback_peer(_silent_peer)
    try:
        with pytest.raises(MailReadinessError, match="timed out while responding"):
            SocketTlsProbe(timeout_s=0.05).smtp_starttls("127.0.0.1", port)
    finally:
        release.set()
        thread.join(timeout=2.0)
        listener.close()


def test_a_refused_smtp_connection_is_a_readiness_finding() -> None:
    """A port nobody listens on is reported by the probe, not raised as a socket error."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    port = int(listener.getsockname()[1])
    listener.close()
    with pytest.raises(MailReadinessError, match=rf"SMTP connection to 127\.0\.0\.1:{port} failed"):
        SocketTlsProbe().smtp_starttls("127.0.0.1", port)
    with pytest.raises(MailReadinessError, match=rf"IMAP connection to 127\.0\.0\.1:{port} failed"):
        SocketTlsProbe().imap_tls("127.0.0.1", port)


def test_a_peer_that_resets_instead_of_answering_is_a_readiness_finding() -> None:
    """A server that resets the connection instead of answering EHLO is reported as a finding.

    The reset follows the client's EHLO, so the connection is established before it: a reset
    sent straight after the greeting can reach the client while its timed connect still checks
    the socket, and would then be reported as a failed connection instead.
    """

    def _greet_then_reset(conn: socket.socket) -> None:
        conn.sendall(b"220 ready\r\n")
        assert conn.recv(4096).startswith(b"EHLO ")
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))

    port, thread, listener = _run_loopback_peer(_greet_then_reset)
    try:
        with pytest.raises(
            MailReadinessError, match=r"SMTP (socket (read|write) failed|server closed)"
        ):
            SocketTlsProbe().smtp_starttls("127.0.0.1", port)
    finally:
        thread.join(timeout=2.0)
        listener.close()


def test_a_server_that_never_accepts_is_reported_as_a_timeout() -> None:
    """A listener whose queue is full drops the handshake, so the connection only times out."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(0)
        address = ("127.0.0.1", int(listener.getsockname()[1]))
        waiting: list[socket.socket] = []
        try:
            for _ in range(4):
                client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                client.setblocking(False)
                client.connect_ex(address)
                waiting.append(client)
            with pytest.raises(MailReadinessError, match=r"IMAP connection to .* timed out"):
                SocketTlsProbe(timeout_s=0.3).imap_tls(*address)
        finally:
            for client in waiting:
                client.close()


def test_a_server_that_stops_reading_is_reported_as_a_timeout() -> None:
    """A command larger than the buffers of a peer that never reads cannot be sent in time."""
    ours, theirs = socket.socketpair()
    with ours, theirs:
        ours.settimeout(0.2)
        with pytest.raises(MailReadinessError, match="timed out while receiving"):
            mail_readiness._write_line(ours, "x" * 8_000_000)


def test_a_command_to_a_server_that_hung_up_is_a_readiness_finding() -> None:
    """A peer that closed its end before the command is reported, not raised as an OSError."""
    ours, theirs = socket.socketpair()
    theirs.close()
    with ours, pytest.raises(MailReadinessError, match="SMTP socket write failed"):
        mail_readiness._write_line(ours, "EHLO probe.example.test")
