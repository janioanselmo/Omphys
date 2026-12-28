"""The files of an update, brought from a server of this machine that speaks TLS."""

from __future__ import annotations

import datetime
import hashlib
import ipaddress
import shutil
import ssl
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event

import pytest

pytest.importorskip("cryptography")

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from omphys_gui.update.install_files import (
    CancelledError,
    DownloadError,
    File,
    WrongFileError,
    check,
    download,
    missing_space,
)

DATA = bytes(range(256)) * 20_000


class Server:
    """What it serves, by path: a content, an address to go to, or an error."""

    def __init__(self, address: str, tls: ssl.SSLContext) -> None:
        self.address = address
        self.tls = tls
        self.answers: dict[str, bytes | str | int] = {"/a.exe": DATA}
        self.told_size = 0
        self.agents: set[str | None] = set()

    def file(self, path: str = "/a.exe") -> File:
        digest = hashlib.sha256(DATA).hexdigest()
        return File("a.exe", self.address + path, len(DATA), digest, 1)


def _ends(folder: Path) -> tuple[ssl.SSLContext, ssl.SSLContext]:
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


@pytest.fixture
def server(tmp_path: Path) -> Iterator[Server]:
    made: Server

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            made.agents.add(self.headers.get("User-Agent"))
            answer = made.answers.get(self.path, 404)
            if isinstance(answer, int):
                self.send_error(answer)
            elif isinstance(answer, str):
                self.send_response(302)
                self.send_header("Location", answer)
                self.end_headers()
            else:
                self.send_response(200)
                self.send_header("Content-Length", str(made.told_size or len(answer)))
                self.end_headers()
                try:
                    self.wfile.write(answer)
                except OSError:  # the reader gave up
                    return

        def log_message(self, *_: object) -> None:
            """Write nothing."""

    ends = _ends(tmp_path)
    listening = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    listening.daemon_threads = True
    listening.block_on_close = False
    listening.socket = ends[0].wrap_socket(listening.socket, server_side=True)
    made = Server(f"https://127.0.0.1:{listening.server_address[1]}", ends[1])
    threading.Thread(target=listening.serve_forever, daemon=True).start()
    yield made
    listening.shutdown()
    listening.server_close()


def _bring(server: Server, folder: Path, file: File | None = None) -> Path:
    return download(file or server.file(), folder, Event(), lambda *_: None, server.tls)


def test_a_file_comes_whole_through_another_address(server: Server, tmp_path: Path) -> None:
    server.answers["/latest"] = "/a.exe"
    told: list[tuple[int, int]] = []
    file = server.file("/latest")
    path = download(file, tmp_path / "d", Event(), lambda *each: told.append(each), server.tls)
    assert path == tmp_path / "d" / "a.exe"
    assert path.read_bytes() == DATA
    assert told[-1] == (len(DATA), len(DATA))
    assert [each.name for each in (tmp_path / "d").iterdir()] == ["a.exe"]
    assert server.agents == {"Omphys"}


def test_only_https_also_after_another_address(server: Server, tmp_path: Path) -> None:
    plain = server.address.replace("https://", "http://")
    for address in (f"{plain}/a.exe", "file:///C:/Windows/win.ini"):
        server.answers["/away"] = address
        for file in (File("a.exe", address, 1, "0" * 64, 1), server.file("/away")):
            with pytest.raises(DownloadError, match=r"not an https address|is not allowed"):
                _bring(server, tmp_path / "d", file)
    assert list((tmp_path / "d").iterdir()) == []


def test_a_server_that_is_not_known_gives_nothing(server: Server, tmp_path: Path) -> None:
    with pytest.raises(DownloadError, match="CERTIFICATE_VERIFY_FAILED"):
        download(server.file(), tmp_path / "d", Event(), lambda *_: None)


@pytest.mark.parametrize(
    "answer",
    [bytes([DATA[0] ^ 1]) + DATA[1:], DATA + b"x", DATA[:-1]],
    ids=["changed", "larger", "smaller"],
)
def test_another_file_is_deleted(server: Server, tmp_path: Path, answer: bytes) -> None:
    server.answers["/a.exe"] = answer
    with pytest.raises(WrongFileError):
        _bring(server, tmp_path / "d")
    assert list((tmp_path / "d").iterdir()) == []


def test_a_download_that_is_cut_is_not_another_file(server: Server, tmp_path: Path) -> None:
    server.answers["/a.exe"] = DATA[:5000]
    server.told_size = len(DATA)
    with pytest.raises(DownloadError):
        _bring(server, tmp_path / "d")
    server.answers["/a.exe"] = 503
    with pytest.raises(DownloadError, match="503"):
        _bring(server, tmp_path / "d")
    assert list((tmp_path / "d").iterdir()) == []


def test_giving_up_deletes_what_came(server: Server, tmp_path: Path) -> None:
    cancel = Event()
    with pytest.raises(CancelledError):
        download(server.file(), tmp_path / "d", cancel, lambda *_: cancel.set(), server.tls)
    assert list((tmp_path / "d").iterdir()) == []


def test_a_file_is_checked_again_and_deleted_if_it_changed(tmp_path: Path) -> None:
    path = tmp_path / "a.exe"
    path.write_bytes(DATA)
    file = File("a.exe", "https://x", len(DATA), hashlib.sha256(DATA).hexdigest(), 1)
    check(file, path)
    path.write_bytes(DATA[::-1])
    with pytest.raises(WrongFileError, match="SHA-256"):
        check(file, path)
    assert not path.exists()
    with pytest.raises(WrongFileError):
        check(file, path)


@pytest.mark.parametrize("name", ["../a.exe", "a/b", "C:a", "", ".a"])
def test_a_name_that_leaves_the_folder_is_refused(name: str) -> None:
    with pytest.raises(ValueError, match="file name"):
        File(name, "https://x", 1, "0" * 64, 1)


def test_the_room_is_counted_for_each_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    usage = shutil.disk_usage(tmp_path)._replace(free=100)
    monkeypatch.setattr(shutil, "disk_usage", lambda _: usage)
    assert missing_space([(tmp_path / "not/yet", 60), (tmp_path, 40)]) == 0
    assert missing_space([(tmp_path / "not/yet", 60), (tmp_path, 50)]) == 10
