"""Opt-in LAN listener helpers. No binding, certificate installation or network probes."""

import base64
from datetime import datetime, timedelta, timezone
from ipaddress import IPv4Address, IPv4Interface, IPv4Network
import json
from pathlib import Path
import secrets
import ssl
import subprocess
from uuid import uuid4

from storage import protect


_RFC1918 = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
_NETWORKS = r"""
$ErrorActionPreference = 'Stop'
$physical = @(Get-NetAdapter -Physical | Where-Object { $_.Status -eq 'Up' } |
    Select-Object -ExpandProperty ifIndex)
$private = @(Get-NetConnectionProfile |
    Where-Object { $_.NetworkCategory -eq 'Private' -and $_.InterfaceIndex -in $physical } |
    Select-Object -ExpandProperty InterfaceIndex)
$rows = @(Get-NetIPAddress -AddressFamily IPv4 -AddressState Preferred |
    Where-Object { $_.InterfaceIndex -in $private -and -not $_.SkipAsSource } |
    Select-Object IPAddress,PrefixLength)
ConvertTo-Json -InputObject $rows -Compress
"""


def addresses() -> list[tuple[str, str]]:
    """Only connected, Private, physical interfaces with an entirely private subnet."""
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _NETWORKS],
            check=True, capture_output=True, timeout=12,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        rows = json.loads(result.stdout)
        candidates = set()
        for row in rows:
            address = IPv4Interface(f"{row['IPAddress']}/{row['PrefixLength']}")
            if not any(address.network.subnet_of(net) for net in _RFC1918):
                continue
            if address.network.prefixlen >= 31 or address.ip in (
                    address.network.network_address, address.network.broadcast_address):
                continue
            candidates.add((str(address.ip), str(address.network)))
        return sorted(candidates)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return []


def _issue(directory: Path, address: IPv4Address, now: datetime) -> None:
    """Create one short-lived trust anchor for one server IP. Never export its key."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    def name(label):
        return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, label)])

    ca_key = ec.generate_private_key(ec.SECP256R1())
    server_key = ec.generate_private_key(ec.SECP256R1())
    issuer = name("Halo Local " + uuid4().hex[:10])
    start = now - timedelta(minutes=5)
    valid_until = start + timedelta(days=30)

    def builder(subject, public_key, ca):
        return (
            x509.CertificateBuilder()
            .subject_name(subject).issuer_name(issuer).public_key(public_key)
            .serial_number(x509.random_serial_number())
            .not_valid_before(start).not_valid_after(valid_until)
            .add_extension(x509.BasicConstraints(ca=ca, path_length=0 if ca else None), True)
            .add_extension(x509.KeyUsage(
                digital_signature=not ca, content_commitment=False, key_encipherment=False,
                data_encipherment=False, key_agreement=False, key_cert_sign=ca, crl_sign=ca,
                encipher_only=False, decipher_only=False,
            ), True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(public_key), False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), False)
        )

    root = builder(issuer, ca_key.public_key(), True).sign(ca_key, hashes.SHA256())
    server = (
        builder(name("Halo PC"), server_key.public_key(), False)
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(address)]), False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
        .sign(ca_key, hashes.SHA256())
    )
    del ca_key
    password = secrets.token_urlsafe(32).encode("ascii")
    key_pem = server_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(password),
    )
    # DPAPI binds the password and the certificate identities to the current user.
    sealed = protect(root.fingerprint(hashes.SHA256()) + server.fingerprint(hashes.SHA256()) + password)
    directory.mkdir(parents=True, exist_ok=False)
    # The tray opens this subdirectory. Only a public certificate belongs there.
    (directory / "public").mkdir()
    for filename, data in (
        ("server-key.pem", key_pem),
        ("server.pem", server.public_bytes(serialization.Encoding.PEM)),
        ("password.dpapi", sealed),
        ("public/Halo.cer", root.public_bytes(serialization.Encoding.DER)),
    ):
        with (directory / filename).open("xb") as output:
            output.write(data)


def _load(directory: Path, address: IPv4Address, now: datetime) -> tuple[ssl.SSLContext, Path, str]:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.x509.oid import ExtendedKeyUsageOID

    public = directory / "public" / "Halo.cer"
    chain = directory / "server.pem"
    key = directory / "server-key.pem"
    root = x509.load_der_x509_certificate(public.read_bytes())
    server = x509.load_pem_x509_certificate(chain.read_bytes())
    for cert in (root, server):
        if not cert.not_valid_before_utc <= now < cert.not_valid_after_utc:
            raise ValueError("本地配对证书不在有效期内")
    root_id = root.fingerprint(hashes.SHA256())
    expected = root_id + server.fingerprint(hashes.SHA256())
    payload = protect((directory / "password.dpapi").read_bytes(), read=True)
    if not payload.startswith(expected) or not key.read_bytes().startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----"):
        raise ValueError("本地配对凭据不匹配")
    san = server.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    usage = server.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    if list(san) != [x509.IPAddress(address)] or list(usage) != [ExtendedKeyUsageOID.SERVER_AUTH]:
        raise ValueError("证书适用范围不匹配")
    root.verify_directly_issued_by(root)
    server.verify_directly_issued_by(root)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(chain, key, password=payload[len(expected):])
    return context, public, root_id.hex(":").upper()


def prepare(folder: Path, ip: str) -> tuple[ssl.SSLContext, Path, str]:
    """Called after owner opt-in. The caller checks membership in addresses() before binding."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.x509 import ExtensionNotFound

    address = IPv4Address(ip)
    if not any(address in net for net in _RFC1918):
        raise ValueError("只支持专用局域网 IPv4")
    now = datetime.now(timezone.utc)
    prefix = f"lan-{address}-"
    for directory in sorted(folder.glob(prefix + "*"), reverse=True):
        if not directory.is_dir() or directory.is_symlink() or directory.is_junction():
            continue
        try:
            return _load(directory, address, now)
        except (ValueError, OSError, InvalidSignature, ExtensionNotFound):
            # Leave expired or incomplete credentials intact for the owner to inspect.
            continue
    directory = folder / (prefix + now.strftime("%Y%m%d%H%M%S") + "-" + uuid4().hex)
    _issue(directory, address, now)
    return _load(directory, address, now)


def qr(url: str) -> str | None:
    """Return an offline PNG with an extra six white modules around the code."""
    if not isinstance(url, str) or not 1 <= len(url) <= 2048 or not url.isascii() or not url.isprintable():
        return None
    try:
        import cv2
    except (ImportError, OSError):
        return None
    try:
        bitmap = cv2.QRCodeEncoder_create().encode(url)
        framed = cv2.copyMakeBorder(bitmap, 6, 6, 6, 6, cv2.BORDER_CONSTANT, value=255)
        enlarged = cv2.resize(framed, None, fx=8, fy=8, interpolation=cv2.INTER_NEAREST)
        ok, encoded = cv2.imencode(".png", enlarged)
        if ok:
            return "data:image/png;base64," + base64.b64encode(encoded).decode("ascii")
    except (AttributeError, cv2.error):
        pass
    return None
