"""A server on this machine that answers as GitHub does with the list of a release, for the tests.

It speaks TLS with a certificate made here, which only the tests trust: the product has no setting
for another address. The keys are made for each session.
"""

from __future__ import annotations

import base64
import datetime
import ipaddress
import json
import ssl
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import NameOID

from omphys_gui.update.notice import Source

LIST = "/omphys-update.json"
KEY = Ed25519PrivateKey.generate()
OTHER_KEY = Ed25519PrivateKey.generate()


def list_of(version: str = "1.5.0", **fields: Any) -> bytes:
    """A list as the release command writes it, with some fields changed."""
    address = f"https://github.com/janioanselmo/Omphys/releases/download/v{version}"
    places = [
        ("engine", "windows-x86_64", f"Omphys-{version}.wsl"),
        ("all", "linux-x86_64", f"Omphys-{version}-Linux-x86_64.sh"),
        ("all", "macos-arm64", f"Omphys-{version}-MacOSX-arm64.sh"),
        ("interface", "windows-x86_64", f"Omphys-GUI-{version}-Windows-x86_64.exe"),
    ]
    content = {
        "format": 1,
        "program": "omphys",
        "version": version,
        "date": "2027-01-15",
        "corrects_results": False,
        "notes": f"https://github.com/janioanselmo/Omphys/releases/tag/v{version}",
        "files": [
            {
                "part": part,
                "system": system,
                "name": name,
                "url": f"{address}/{name}",
                "size": 1000,
                "sha256": "0" * 64,
                "installed_size": 3000,
            }
            for part, system, name in places
        ],
        **fields,
    }
    return (json.dumps(content, indent=2) + "\n").encode("ascii")


def signed(data: bytes, key: Ed25519PrivateKey = KEY) -> bytes:
    return base64.b64encode(key.sign(data)) + b"\n"


class Server:
    """What it serves and what it was asked."""

    def __init__(self, address: str, tls: ssl.SSLContext) -> None:
        self.source = Source(
            "omphys", address + LIST, (KEY.public_key().public_bytes_raw(),), "Omphys", tls
        )
        self.answers: dict[str, bytes | int | str] = {}
        """By path: a content, an error or the address to go to instead."""
        self.requests: list[tuple[str, dict[str, str]]] = []
        self.wait = 0.0
        self.drip = 0.0
        """Seconds between one byte and the next."""
        self.serve(list_of())

    def serve(self, data: bytes, signature: bytes | None = None) -> None:
        self.answers[LIST] = data
        self.answers[f"{LIST}.sig"] = signed(data) if signature is None else signature


@contextmanager
def release_server(folder: Path) -> Iterator[Server]:
    certificate, tls = _certificate(folder)
    server: Server

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            server.requests.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
            time.sleep(server.wait)
            answer = server.answers.get(self.path, 404)
            if isinstance(answer, int):
                self.send_error(answer)
            elif isinstance(answer, str):
                self.send_response(302)
                self.send_header("Location", answer)
                self.end_headers()
            else:
                self.send_response(200)
                self.send_header("Content-Length", str(len(answer)))
                self.end_headers()
                self._send(answer)

        def _send(self, data: bytes) -> None:
            try:
                if not server.drip:
                    self.wfile.write(data)
                    return
                for byte in data:
                    self.wfile.write(bytes([byte]))
                    time.sleep(server.drip)
            except OSError:  # the reader gave up
                return

        def log_message(self, *_: object) -> None:
            """Write nothing."""

    listening = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    listening.daemon_threads = True
    listening.block_on_close = False
    listening.socket = certificate.wrap_socket(listening.socket, server_side=True)
    server = Server(f"https://127.0.0.1:{listening.server_address[1]}", tls)
    threading.Thread(target=listening.serve_forever, daemon=True).start()
    try:
        yield server
    finally:
        listening.shutdown()
        listening.server_close()


def _certificate(folder: Path) -> tuple[ssl.SSLContext, ssl.SSLContext]:
    """Return the two ends: that of the server, and that of a client that trusts it."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "tests of Omphys")])
    now = datetime.datetime.now(datetime.UTC)
    here = x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))])
    made = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(here, critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    pem = made.public_bytes(serialization.Encoding.PEM)
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    (folder / "server.pem").write_bytes(private + pem)
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.minimum_version = ssl.TLSVersion.TLSv1_2
    server.load_cert_chain(folder / "server.pem")
    client = ssl.create_default_context(cadata=pem.decode())
    client.verify_flags &= ~ssl.VERIFY_X509_STRICT  # it wants extensions this one has not
    return server, client
