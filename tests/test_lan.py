"""Offline tests. Explicitly bind only IPv4 loopback, never an actual LAN adapter."""

import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from ipaddress import IPv4Address
import json
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import lan


HOST = "192.168.42.55"  # Certificate name only. No connections use this address.


def loopback_request(server, client, server_name):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.settimeout(4)
        listener.listen(1)

        def serve():
            raw, remote = listener.accept()
            with raw:
                raw.settimeout(4)
                with server.wrap_socket(raw, server_side=True) as conn:
                    if remote[0] == "127.0.0.1" and conn.recv(1024).startswith(b"GET / HTTP/1.1"):
                        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")

        with ThreadPoolExecutor(max_workers=1) as pool:
            done = pool.submit(serve)
            with socket.create_connection(listener.getsockname(), timeout=4) as raw:
                with client.wrap_socket(raw, server_hostname=server_name) as conn:
                    conn.sendall(b"GET / HTTP/1.1\r\nHost: local\r\nConnection: close\r\n\r\n")
                    response = conn.recv(1024)
            done.result()
            return response


@unittest.skipUnless(sys.platform == "win32", "Windows DPAPI and PowerShell")
class LanTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="morning-lan-test-")
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)

    def test_address_scope(self):
        data = [
            ("192.168.42.55", 24), ("192.168.42.55", 24), ("10.0.2.1", 16), ("172.31.8.66", 22),
            ("172.32.1.4", 24), ("127.0.0.1", 8), ("169.254.1.2", 16), ("198.18.0.1", 30),
            ("192.168.1.1", 8), ("100.64.0.1", 20), ("203.0.113.1", 24),
        ]
        rows = [{"IPAddress": ip, "PrefixLength": prefix} for ip, prefix in data]
        with patch.object(subprocess, "run") as run:
            run.return_value.stdout = json.dumps(rows).encode()
            self.assertEqual(lan.addresses(), [
                ("10.0.2.1", "10.0.0.0/16"), ("172.31.8.66", "172.31.8.0/22"),
                ("192.168.42.55", "192.168.42.0/24"),
            ])
            command = run.call_args.args[0]
            self.assertIn("-NoProfile", command)
            self.assertIn("NetworkCategory -eq 'Private'", command[-1])
            self.assertIn("Get-NetAdapter -Physical", command[-1])
            run.side_effect = subprocess.TimeoutExpired("powershell", 1)
            self.assertEqual(lan.addresses(), [])
        for bad in ("127.0.0.1", "0.0.0.0", "8.8.8.8", "169.254.10.1", "::1", "example.org"):
            with self.assertRaises(ValueError):
                lan.prepare(self.folder, bad)
        self.assertFalse(list(self.folder.iterdir()))

    def test_leaf_and_root_protection(self):
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.serialization import load_pem_private_key
        from cryptography.x509.oid import ExtendedKeyUsageOID

        context, public, fingerprint = lan.prepare(self.folder, HOST)
        self.assertGreaterEqual(context.minimum_version, ssl.TLSVersion.TLSv1_2)
        self.assertEqual(list(public.parent.iterdir()), [public])
        private = public.parent.parent
        self.assertEqual({p.name for p in private.iterdir()}, {
            "public", "server-key.pem", "server.pem", "password.dpapi",
        })
        root = x509.load_der_x509_certificate(public.read_bytes())
        leaf = x509.load_pem_x509_certificate((private / "server.pem").read_bytes())
        root.verify_directly_issued_by(root)
        leaf.verify_directly_issued_by(root)
        self.assertEqual(root.fingerprint(hashes.SHA256()).hex(":").upper(), fingerprint)
        self.assertEqual(root.not_valid_after_utc - root.not_valid_before_utc, timedelta(days=30))
        self.assertEqual(root.not_valid_after_utc, leaf.not_valid_after_utc)
        self.assertTrue(root.extensions.get_extension_for_class(x509.BasicConstraints).value.ca)
        self.assertFalse(leaf.extensions.get_extension_for_class(x509.BasicConstraints).value.ca)
        self.assertEqual(list(leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value),
                         [x509.IPAddress(IPv4Address(HOST))])
        self.assertEqual(list(leaf.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value),
                         [ExtendedKeyUsageOID.SERVER_AUTH])
        key = (private / "server-key.pem").read_bytes()
        self.assertTrue(key.startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----"))
        with self.assertRaises(TypeError):
            load_pem_private_key(key, password=None)

    def test_reuse_rotation_no_overwrite(self):
        _, original, fingerprint = lan.prepare(self.folder, HOST)
        def contents():
            return {p: (p.read_bytes(), p.stat().st_mtime_ns)
                    for p in original.parent.parent.rglob("*") if p.is_file()}
        previous = contents()
        self.assertEqual(lan.prepare(self.folder, HOST)[1:], (original, fingerprint))
        self.assertNotEqual(lan.prepare(self.folder, "192.168.42.56")[1], original)
        with patch.object(lan, "datetime") as clock:
            clock.now.return_value = datetime.now(timezone.utc) + timedelta(days=31)
            _, renewed, new_id = lan.prepare(self.folder, HOST)
            self.assertNotEqual(renewed, original)
            self.assertNotEqual(new_id, fingerprint)
            self.assertEqual(lan.prepare(self.folder, HOST)[1:], (renewed, new_id))
        self.assertEqual(previous, contents())

    def test_https_loopback_only(self):
        server, public, _ = lan.prepare(self.folder, HOST)
        client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        client.verify_flags |= ssl.VERIFY_X509_STRICT
        with self.assertRaises(ssl.SSLCertVerificationError):
            loopback_request(server, client, HOST)
        client.load_verify_locations(cadata=public.read_bytes())
        with self.assertRaises(ssl.SSLCertVerificationError):
            loopback_request(server, client, "192.168.42.56")
        self.assertTrue(loopback_request(server, client, HOST).endswith(b"\r\n\r\nok"))

    def test_offline_qr_roundtrip(self):
        import cv2
        import numpy as np

        url = f"https://{HOST}:8443/phone#test-data"
        data = lan.qr(url)
        self.assertTrue(data.startswith("data:image/png;base64,"))
        blob = base64.b64decode(data.split(",", 1)[1], validate=True)
        image = cv2.imdecode(np.frombuffer(blob, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
        self.assertTrue((image[:48, :] == 255).all())
        self.assertTrue((image[:, :48] == 255).all())
        self.assertEqual(cv2.QRCodeDetector().detectAndDecode(image)[0], url)
        self.assertIsNone(lan.qr(""))
