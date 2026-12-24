# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mail Provider Readiness
"""Provider-readiness checks for safely enabling real mail delivery."""

from __future__ import annotations

# subprocess is used only for fixed `dig` DNS lookups; no shell, credentials, or send path.
import json
import math
import re
import socket
import ssl
import subprocess  # nosec B404
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


class MailReadinessError(RuntimeError):
    """Raised when mail provider readiness cannot be evaluated safely."""


class DnsResolver(Protocol):
    """DNS resolver boundary used by provider-readiness checks."""

    def mx_records(self, domain: str) -> tuple[str, ...]:
        """Return MX hostnames for a domain."""
        ...

    def txt_records(self, name: str) -> tuple[str, ...]:
        """Return TXT record values for a DNS name."""
        ...


class TlsProbe(Protocol):
    """TLS probe boundary for provider-readiness checks."""

    def smtp_starttls(self, host: str, port: int) -> str:
        """Verify SMTP STARTTLS and return TLS evidence text."""
        ...

    def imap_tls(self, host: str, port: int) -> str:
        """Verify IMAP TLS and return TLS evidence text."""
        ...


@dataclass(frozen=True)
class MailReadinessConfig:
    """Configuration for provider-readiness evaluation.

    Attributes
    ----------
    domain : str
        Mail domain whose DNS alignment is checked.
    provider_mx_suffix : str
        Required suffix for accepted MX hostnames.
    spf_include : str
        Required SPF include token.
    dkim_selector : str
        DKIM selector expected for the provider.
    smtp_host : str
        SMTP submission hostname.
    smtp_port : int
        SMTP STARTTLS submission port.
    imap_host : str
        IMAP TLS hostname.
    imap_port : int
        IMAP TLS port.
    allow_real_send : bool
        Current real-send flag state. If true, full seed evidence is required.
    seed_evidence_path : Path | None
        Optional captured controlled-send evidence file.
    role_mailbox_inventory_path : Path | None
        Optional reviewed role-mailbox inventory evidence.
    legal_review_path : Path | None
        Optional legal/compliance review evidence.
    require_real_send_ready : bool
        Whether absence of seed-send evidence should fail the command even when
        ``allow_real_send`` is false.
    """

    domain: str = "fluctara.com"
    provider_mx_suffix: str = ".webhouse.sk"
    spf_include: str = "include:_spf.webhouse.sk"
    dkim_selector: str = "webhouse"
    smtp_host: str = "mail.webhouse.sk"
    smtp_port: int = 587
    imap_host: str = "mail.webhouse.sk"
    imap_port: int = 993
    allow_real_send: bool = False
    seed_evidence_path: Path | None = None
    role_mailbox_inventory_path: Path | None = None
    legal_review_path: Path | None = None
    require_real_send_ready: bool = False


@dataclass(frozen=True)
class MailReadinessCheck:
    """One provider-readiness check with redacted evidence."""

    name: str
    passed: bool
    summary: str
    evidence: str


@dataclass(frozen=True)
class MailReadinessReport:
    """Aggregated provider-readiness report for deployment gates."""

    checks: tuple[MailReadinessCheck, ...]
    dns_tls_ready: bool
    real_send_ready: bool
    imap_host: str | None = None
    imap_port: int | None = None

    @property
    def deployment_safe(self) -> bool:
        """Return whether the current configuration is safe to keep deployed."""
        checks_passed = all(check.passed for check in self.checks)
        return checks_passed and (self.real_send_ready or not self._real_send_flag_enabled())

    def to_json(self) -> str:
        """Serialise the report as deterministic JSON for deploy scripts."""
        payload = {
            "deployment_safe": self.deployment_safe,
            "dns_tls_ready": self.dns_tls_ready,
            "real_send_ready": self.real_send_ready,
            "imap_host": self.imap_host,
            "imap_port": self.imap_port,
            "checks": [
                {
                    "name": check.name,
                    "passed": check.passed,
                    "summary": check.summary,
                    "evidence": check.evidence,
                }
                for check in self.checks
            ],
        }
        return json.dumps(payload, indent=2, sort_keys=True)

    def render_text(self) -> str:
        """Render the report for human operators without exposing secrets."""
        lines = [
            f"deployment_safe={str(self.deployment_safe).lower()}",
            f"dns_tls_ready={str(self.dns_tls_ready).lower()}",
            f"real_send_ready={str(self.real_send_ready).lower()}",
        ]
        for check in self.checks:
            status = "PASS" if check.passed else "FAIL"
            lines.append(f"[{status}] {check.name}: {check.summary} ({check.evidence})")
        return "\n".join(lines)

    def _real_send_flag_enabled(self) -> bool:
        """Read the recorded send flag and default to disabled if its check is absent."""
        for check in self.checks:
            if check.name == "real_send_flag":
                return "enabled" in check.evidence
        return False


class DigDnsResolver:
    """DNS resolver that shells out to ``dig`` without invoking a shell."""

    def mx_records(self, domain: str) -> tuple[str, ...]:
        """Return MX hostnames for ``domain`` using ``dig +short MX``."""
        records = _run_dig("+short", "MX", domain)
        hosts: list[str] = []
        for record in records:
            parts = record.split()
            hosts.append(parts[-1].rstrip(".").lower())
        return tuple(hosts)

    def txt_records(self, name: str) -> tuple[str, ...]:
        """Return TXT record strings for ``name`` using ``dig +short TXT``."""
        return tuple(_unquote_txt_record(record) for record in _run_dig("+short", "TXT", name))


class SocketTlsProbe:
    """TLS probe that verifies SMTP STARTTLS and IMAP TLS certificates."""

    def __init__(self, *, timeout_s: float = 10.0) -> None:
        """Initialise the probe with a positive finite socket timeout in seconds."""
        if isinstance(timeout_s, bool) or not math.isfinite(timeout_s) or timeout_s <= 0.0:
            raise ValueError("timeout_s must be a positive finite number")
        self._timeout_s = timeout_s

    def smtp_starttls(self, host: str, port: int) -> str:
        """Verify SMTP STARTTLS with certificate validation."""
        context = ssl.create_default_context()
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        with _connect("SMTP", host, port, self._timeout_s) as raw:
            _read_smtp_response(raw)
            _write_line(raw, f"EHLO {socket.getfqdn()}")
            _read_smtp_multiline(raw)
            _write_line(raw, "STARTTLS")
            response = _read_smtp_response(raw)
            if not response.startswith("220"):
                raise MailReadinessError(f"SMTP STARTTLS refused by {host}:{port}")
            with context.wrap_socket(raw, server_hostname=host) as tls:
                version = tls.version() or "unknown"
                return f"{version} {_cipher_name(tls)}"

    def imap_tls(self, host: str, port: int) -> str:
        """Verify IMAP TLS with certificate validation."""
        context = ssl.create_default_context()
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        with (
            _connect("IMAP", host, port, self._timeout_s) as raw,
            context.wrap_socket(raw, server_hostname=host) as tls,
        ):
            version = tls.version() or "unknown"
            return f"{version} {_cipher_name(tls)}"


def run_webhouse_mail_readiness(
    config: MailReadinessConfig,
    *,
    resolver: DnsResolver | None = None,
    tls_probe: TlsProbe | None = None,
) -> MailReadinessReport:
    """Evaluate WebHouse mail readiness without sending any email.

    Parameters
    ----------
    config : MailReadinessConfig
        Provider and gate configuration.
    resolver : DnsResolver | None
        Optional DNS resolver injection for tests or offline evidence adapters.
    tls_probe : TlsProbe | None
        Optional TLS probe injection for tests or offline evidence adapters.

    Returns
    -------
    MailReadinessReport
        DNS, TLS, seed-evidence, and real-send gate results.
    """
    dns = resolver or DigDnsResolver()
    tls = tls_probe or SocketTlsProbe()
    checks = (
        _mx_check(config, dns),
        _spf_check(config, dns),
        _dmarc_check(config, dns),
        _dkim_check(config, dns),
        _smtp_tls_check(config, tls),
        _imap_tls_check(config, tls),
        _role_mailbox_check(config),
        _legal_review_check(config),
        _seed_evidence_check(config),
        _real_send_flag_check(config),
    )
    dns_tls_ready = all(check.passed for check in checks[:6])
    by_name = {check.name: check for check in checks}
    real_send_ready = (
        dns_tls_ready
        and config.role_mailbox_inventory_path is not None
        and config.legal_review_path is not None
        and config.seed_evidence_path is not None
        and by_name["role_mailboxes"].passed
        and by_name["legal_review"].passed
        and by_name["seed_evidence"].passed
        and by_name["real_send_flag"].passed
    )
    return MailReadinessReport(
        checks=checks,
        dns_tls_ready=dns_tls_ready,
        real_send_ready=real_send_ready,
        imap_host=config.imap_host,
        imap_port=config.imap_port,
    )


def _mx_check(config: MailReadinessConfig, resolver: DnsResolver) -> MailReadinessCheck:
    """Require at least one MX record and match every host against the provider suffix."""
    try:
        records = resolver.mx_records(config.domain)
    except MailReadinessError as exc:
        return _failed("mx", "MX lookup failed", str(exc))
    wanted = config.provider_mx_suffix.strip(".").lower()
    matched = [record for record in records if record.rstrip(".").lower().endswith(wanted)]
    passed = bool(records) and len(matched) == len(records)
    evidence = _join_evidence(records)
    summary = "all MX records use the configured provider" if passed else "MX records drifted"
    return MailReadinessCheck("mx", passed, summary, evidence)


def _spf_check(config: MailReadinessConfig, resolver: DnsResolver) -> MailReadinessCheck:
    """Check for one SPF record with the configured include and no explicit permissive all."""
    try:
        txt_records = resolver.txt_records(config.domain)
    except MailReadinessError as exc:
        return _failed("spf", "SPF lookup failed", str(exc))
    spf_records = [record for record in txt_records if record.lower().startswith("v=spf1")]
    joined = " ".join(spf_records)
    passed = (
        len(spf_records) == 1
        and config.spf_include in joined
        and "+all" not in joined.lower()
        and not re.search(r"(?:^|\s)[?~]all(?:\s|$)", joined.lower())
    )
    summary = "SPF includes provider and is fail-closed" if passed else "SPF is missing or weak"
    return MailReadinessCheck("spf", passed, summary, _join_evidence(spf_records))


def _dmarc_check(config: MailReadinessConfig, resolver: DnsResolver) -> MailReadinessCheck:
    """Require a DMARC policy of quarantine or reject at the configured domain."""
    try:
        records = resolver.txt_records(f"_dmarc.{config.domain}")
    except MailReadinessError as exc:
        return _failed("dmarc", "DMARC lookup failed", str(exc))
    dmarc_records = [record for record in records if record.lower().startswith("v=dmarc1")]
    policy = _dmarc_policy(dmarc_records)
    passed = policy in {"quarantine", "reject"}
    summary = "DMARC policy is quarantine or reject" if passed else "DMARC policy is absent or weak"
    return MailReadinessCheck("dmarc", passed, summary, _join_evidence(dmarc_records))


def _dkim_check(config: MailReadinessConfig, resolver: DnsResolver) -> MailReadinessCheck:
    """Look for a DKIM version and public key tag at the configured selector."""
    name = f"{config.dkim_selector}._domainkey.{config.domain}"
    try:
        records = resolver.txt_records(name)
    except MailReadinessError as exc:
        return _failed("dkim", "DKIM lookup failed", str(exc))
    dkim_records = [record for record in records if "v=DKIM1" in record or "v=dkim1" in record]
    passed = bool(dkim_records) and any("p=" in record for record in dkim_records)
    summary = "DKIM selector exists" if passed else "DKIM selector is missing"
    return MailReadinessCheck("dkim", passed, summary, name)


def _smtp_tls_check(config: MailReadinessConfig, tls_probe: TlsProbe) -> MailReadinessCheck:
    """Report whether the SMTP probe negotiated STARTTLS with the configured server."""
    try:
        evidence = tls_probe.smtp_starttls(config.smtp_host, config.smtp_port)
    except MailReadinessError as exc:
        return _failed("smtp_starttls", "SMTP STARTTLS verification failed", str(exc))
    return MailReadinessCheck("smtp_starttls", True, "SMTP STARTTLS verifies", evidence)


def _imap_tls_check(config: MailReadinessConfig, tls_probe: TlsProbe) -> MailReadinessCheck:
    """Report whether the IMAP probe verified TLS on the configured host and port."""
    try:
        evidence = tls_probe.imap_tls(config.imap_host, config.imap_port)
    except MailReadinessError as exc:
        return _failed("imap_tls", "IMAP TLS verification failed", str(exc))
    return MailReadinessCheck("imap_tls", True, "IMAP TLS verifies", evidence)


def _role_mailbox_check(config: MailReadinessConfig) -> MailReadinessCheck:
    """Check the role mailbox inventory against the requested readiness mode."""
    return _evidence_file_check(
        name="role_mailboxes",
        path=config.role_mailbox_inventory_path,
        deferred_summary="role mailbox inventory is deferred",
        required_summary="role mailbox inventory is required",
        ready_summary="role mailbox inventory evidence exists",
        config=config,
    )


def _legal_review_check(config: MailReadinessConfig) -> MailReadinessCheck:
    """Check whether the legal review file is available when sending requires it."""
    return _evidence_file_check(
        name="legal_review",
        path=config.legal_review_path,
        deferred_summary="legal review is deferred",
        required_summary="legal review evidence is required",
        ready_summary="legal review evidence exists",
        config=config,
    )


def _seed_evidence_check(config: MailReadinessConfig) -> MailReadinessCheck:
    """Look for a message ID and passing DMARC plus either DKIM or SPF in seed evidence."""
    if config.seed_evidence_path is None:
        passed = not config.require_real_send_ready and not config.allow_real_send
        summary = (
            "controlled seed evidence is deferred"
            if passed
            else "controlled seed evidence is required"
        )
        return MailReadinessCheck("seed_evidence", passed, summary, "not provided")

    path = config.seed_evidence_path.expanduser()
    try:
        evidence = path.read_text(encoding="utf-8")
    except OSError as exc:
        return _failed("seed_evidence", "controlled seed evidence cannot be read", str(exc))

    lower = evidence.lower()
    has_auth_results = "authentication-results" in lower
    has_dmarc_pass = "dmarc=pass" in lower
    has_dkim_or_spf_pass = "dkim=pass" in lower or "spf=pass" in lower
    has_message_id = "message-id:" in lower or "provider-message-id:" in lower
    passed = has_auth_results and has_dmarc_pass and has_dkim_or_spf_pass and has_message_id
    summary = "controlled seed send passed alignment" if passed else "seed evidence is incomplete"
    return MailReadinessCheck("seed_evidence", passed, summary, _redacted_path(path))


def _evidence_file_check(
    *,
    name: str,
    path: Path | None,
    deferred_summary: str,
    required_summary: str,
    ready_summary: str,
    config: MailReadinessConfig,
) -> MailReadinessCheck:
    """Allow deferred evidence only when neither sending nor send readiness is requested."""
    if path is None:
        passed = not config.require_real_send_ready and not config.allow_real_send
        summary = deferred_summary if passed else required_summary
        return MailReadinessCheck(name, passed, summary, "not provided")
    resolved = path.expanduser()
    try:
        content = resolved.read_text(encoding="utf-8").strip()
    except OSError as exc:
        return _failed(name, f"{required_summary}; evidence cannot be read", str(exc))
    passed = bool(content)
    summary = ready_summary if passed else required_summary
    return MailReadinessCheck(name, passed, summary, _redacted_path(resolved))


def _real_send_flag_check(config: MailReadinessConfig) -> MailReadinessCheck:
    """Reject an enabled send flag without a configured seed evidence file."""
    if config.allow_real_send and config.seed_evidence_path is None:
        return MailReadinessCheck(
            "real_send_flag",
            False,
            "real-send flag cannot be enabled before seed evidence",
            "enabled without seed evidence",
        )
    return MailReadinessCheck(
        "real_send_flag",
        True,
        "real-send flag state is compatible with readiness evidence",
        "enabled" if config.allow_real_send else "disabled",
    )


def _dmarc_policy(records: Iterable[str]) -> str | None:
    """Read the first DMARC policy tag and normalise its value for comparison."""
    for record in records:
        for part in record.split(";"):
            key, separator, value = part.strip().partition("=")
            if separator and key.lower() == "p":
                return value.strip().lower()
    return None


def _failed(name: str, summary: str, evidence: str) -> MailReadinessCheck:
    """Record a failed readiness check with its summary and supporting evidence."""
    return MailReadinessCheck(name, False, summary, evidence)


def _join_evidence(values: Sequence[str]) -> str:
    """Join evidence values for display and label an empty result explicitly."""
    if not values:
        return "none"
    return ", ".join(values)


def _redacted_path(path: Path) -> str:
    """Expand the home directory and resolve the evidence path for the report."""
    return str(path.expanduser().resolve())


def _run_dig(*args: str) -> tuple[str, ...]:
    """Run dig with a time limit and collect the nonempty response lines."""
    try:
        # Fixed executable with shell=False; user values are dig arguments only.
        completed = subprocess.run(  # nosec B603
            ("dig", *args),
            check=False,
            capture_output=True,
            text=True,
            timeout=15.0,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise MailReadinessError(f"dig failed: {exc}") from exc
    if completed.returncode != 0:
        detail = completed.stderr.strip() or f"dig exited {completed.returncode}"
        raise MailReadinessError(detail)
    return tuple(line.strip() for line in completed.stdout.splitlines() if line.strip())


def _unquote_txt_record(record: str) -> str:
    """Join quoted TXT fragments in order and trim unquoted responses."""
    parts = re.findall(r'"([^"]*)"', record)
    if parts:
        return "".join(parts)
    return record.strip()


def _connect(protocol: str, host: str, port: int, timeout_s: float) -> socket.socket:
    """Open the probe's TCP connection; a refused, reset or timed-out connect is a finding."""
    try:
        return socket.create_connection((host, port), timeout=timeout_s)
    except TimeoutError as exc:
        raise MailReadinessError(f"{protocol} connection to {host}:{port} timed out") from exc
    except OSError as exc:
        raise MailReadinessError(f"{protocol} connection to {host}:{port} failed: {exc}") from exc


def _write_line(sock: socket.socket, line: str) -> None:
    """Send an ASCII command terminated by the SMTP line ending."""
    try:
        sock.sendall(f"{line}\r\n".encode("ascii"))
    except TimeoutError as exc:
        raise MailReadinessError("SMTP server timed out while receiving") from exc
    except OSError as exc:
        raise MailReadinessError(f"SMTP socket write failed: {exc}") from exc


def _read_smtp_response(sock: socket.socket) -> str:
    """Read one SMTP response chunk and replace undecodable ASCII bytes."""
    try:
        line = sock.recv(4096).decode("ascii", errors="replace")
    except TimeoutError as exc:
        raise MailReadinessError("SMTP server timed out while responding") from exc
    except OSError as exc:
        raise MailReadinessError(f"SMTP socket read failed: {exc}") from exc
    if not line:
        raise MailReadinessError("SMTP server closed the connection")
    return line


def _read_smtp_multiline(sock: socket.socket) -> str:
    """Collect SMTP response chunks until the final reply line arrives."""
    chunks = [_read_smtp_response(sock)]
    while not _smtp_response_complete("".join(chunks)):
        chunks.append(_read_smtp_response(sock))
    return "".join(chunks)


def _smtp_response_complete(response: str) -> bool:
    """Recognise a final SMTP line by the three-digit code followed by a space."""
    lines = [line for line in response.splitlines() if line]
    if not lines:
        return False
    last_line = lines[-1]
    return len(last_line) >= 4 and last_line[:3].isdigit() and last_line[3] == " "


def _cipher_name(tls: ssl.SSLSocket) -> str:
    """Return the negotiated cipher name or an explicit unknown value."""
    cipher = tls.cipher()
    if cipher is None:
        return "unknown"
    return cipher[0]
