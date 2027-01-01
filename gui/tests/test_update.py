"""The notice of new versions, without Qt (ADR 0074): the list, its signature, the network."""

from __future__ import annotations

import ast
import datetime
import importlib.util
import json
import ssl
import sys
import time
from collections.abc import Iterator
from dataclasses import replace
from importlib import metadata
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

# The FEM environments do not have it.
pytest.importorskip("cryptography")

from omphys_gui.update import installed, notice, old_versions, versions
from omphys_gui.update.installed import Installed, Way
from omphys_gui.update.versions import is_older

from . import release_server as rs

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "scripts" / "tests" / "data" / "update-list" / "cases.json"
KEYS = ROOT / "scripts" / "update_keys.json"


def _load(name: str, file: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, file)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def server(tmp_path: Path) -> Iterator[Any]:
    with rs.release_server(tmp_path) as running:
        yield running


# ------------------------------------------------------------------ the format and the keys
def _cases() -> dict[str, Any]:
    found: dict[str, Any] = json.loads(CASES.read_text(encoding="utf-8"))
    return found


@pytest.mark.parametrize("case", _cases()["cases"], ids=lambda case: case["name"])
def test_the_common_cases_of_every_reader(case: dict[str, str]) -> None:
    keys = notice.read_keys(json.dumps(_cases()["public_keys"]))
    source = notice.Source("omphys", "https://example.org/list", keys, "Omphys")
    data = (CASES.parent / case["list"]).read_bytes()
    signature = (CASES.parent / f"{case['list']}.sig").read_bytes()
    wrong = {"bad-signature": notice.SignatureError, "bad-list": notice.FormatError}
    if case["answer"] == "accept":
        assert notice.read(data, signature, source).version
    else:
        with pytest.raises(wrong[case["answer"]]):
            notice.read(data, signature, source)


def test_the_keys_of_the_package_are_those_of_the_release_command() -> None:
    inside = Path(notice.__file__).with_name("keys.json").read_text(encoding="utf-8")
    assert json.loads(inside) == json.loads(KEYS.read_text(encoding="utf-8"))
    published = _cases()["public_keys"].values()
    assert not set(json.loads(inside).values()) & set(published), "the keys of RFC 8032"


def test_a_key_must_have_its_32_bytes() -> None:
    assert notice.read_keys('{"main": null, "reserve": null}') == ()
    with pytest.raises(ValueError, match="32 bytes"):
        notice.read_keys('{"main": "AAAA"}')


def _source(*keys: bytes) -> notice.Source:
    mine = rs.KEY.public_key().public_bytes_raw()
    return notice.Source("omphys", "https://example.org/list", keys or (mine,), "Omphys")


def test_a_good_list_is_read_with_either_key() -> None:
    data = rs.list_of(corrects_results=True, later="a field of tomorrow")
    other = rs.OTHER_KEY.public_key().public_bytes_raw()
    for source in (_source(), _source(other, *_source().keys)):
        release = notice.read(data, rs.signed(data), source)
        assert (release.version, release.corrects_results) == ("1.5.0", True)
        assert release.date == datetime.date(2027, 1, 15)
    engine = release.file("windows-x86_64", "interface", "all")
    assert engine is not None and engine.name.endswith(".exe")
    assert release.file("plan9-mips", "all") is None


def test_every_byte_counts() -> None:
    data = rs.list_of()
    signature = rs.signed(data)
    for place in range(0, len(data), 97):
        changed = bytearray(data)
        changed[place] ^= 1
        with pytest.raises(notice.SignatureError):
            notice.read(bytes(changed), signature, _source())


def test_another_key_and_a_damaged_signature_are_refused_before_the_list_is_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(notice, "_read_list", lambda *_: pytest.fail("the list was read"))
    data = rs.list_of()
    good = rs.signed(data)
    for signature in (rs.signed(data, rs.OTHER_KEY), b"", b"no", good[:-1], good[:40], good * 2):
        with pytest.raises(notice.SignatureError):
            notice.read(data, signature, _source())


@pytest.mark.parametrize(
    "fields",
    [
        {"format": 2},
        {"format": True},
        {"program": "another"},
        {"version": "1.5"},
        {"version": 15},
        {"date": None},
        {"date": "2027-02-30"},
        {"corrects_results": None},
        {"notes": "http://example.org"},
        {"files": []},
        {"files": {}},
        {"files": ["x"]},
    ],
)
def test_a_signed_list_of_another_kind_is_refused(fields: dict[str, Any]) -> None:
    data = rs.list_of(**fields)
    with pytest.raises(notice.FormatError):
        notice.read(data, rs.signed(data), _source())


def test_signed_text_that_is_no_object_or_has_an_endless_number_is_refused() -> None:
    for data in (b"[]", b"[" * 60000, b'{"format": 1' + b"0" * 5000 + b"}", b"\xff"):
        with pytest.raises(notice.FormatError):
            notice.read(data, rs.signed(data), _source())


@pytest.mark.parametrize(
    ("offered", "running", "newer"),
    [
        ("1.5.0", "1.4.0", True),
        ("1.10.0", "1.9.9", True),
        ("2.0.0", "1.99.99", True),
        ("1.4.0", "1.4.0", False),
        ("1.3.9", "1.4.0", False),
        ("1.5.0", "1.5.0rc1", True),
        ("1.5.0", "1.5.0.dev3", True),
        ("1.5.0", "1.5.0+local", False),
        ("1.5.0", "1.5.0.post1", False),
        ("1.4.0", "1.5.0rc1", False),
        ("2.0.0", "2.0.0rc1", True),
        ("2.0.0", "2.0.0rc12", True),
        ("2.0.0rc10", "2.0.0rc9", True),
        ("2.0.0rc1", "1.7.0", True),
        ("1.7.1", "2.0.0rc1", False),
        ("2.0.0-rc1", "2.0.0rc1", False),
        ("1.5.0", "unknown", False),
        ("9" * 5000 + ".0.0", "1.4.0", False),
    ],
)
def test_versions_are_compared_as_numbers(offered: str, running: str, newer: bool) -> None:
    assert is_older(running, offered) is newer


def test_a_candidate_is_known_by_its_number() -> None:
    before = ("2.0.0rc1", "2.0.0-rc.1", "2.0.0b2", "2.0.0.dev3")
    after = ("2.0.0", "2.0.0+local", "2.0.0.post1", "unknown")
    assert [versions.is_before_release(version) for version in (*before, *after)] == (
        [True] * 4 + [False] * 4
    )


def test_the_list_of_a_candidate_is_read_for_its_own_interface() -> None:
    data = rs.list_of("2.0.0rc1")
    assert notice.read(data, rs.signed(data), _source()).version == "2.0.0rc1"


def test_the_check_of_the_day() -> None:
    today = datetime.date(2027, 1, 15)
    assert notice.is_due("", today)
    assert not notice.is_due("2027-01-15", today)
    assert notice.is_due("2027-01-14", today)
    assert notice.is_due("2099-01-01", today)  # the clock was wrong, and is not any more


def test_the_variable_that_turns_the_checks_off() -> None:
    assert [notice.turned_off({"X": value}, "X") for value in ("1", "yes", "0", " ")] == [
        True,
        True,
        False,
        False,
    ]
    assert not notice.turned_off({}, "X")


# ------------------------------------------------------------------ the network
def test_the_request_says_the_name_of_the_program_and_nothing_else(server: Any) -> None:
    assert notice.latest(server.source).version == "1.5.0"
    assert [path for path, _ in server.requests] == [rs.LIST, f"{rs.LIST}.sig"]
    for _, headers in server.requests:
        assert headers.pop("host").startswith("127.0.0.1")
        assert headers == {
            "user-agent": "Omphys",
            "accept-encoding": "identity",
            "connection": "close",
        }


def test_the_server_may_send_to_another_address_with_tls_only(server: Any) -> None:
    server.answers["/elsewhere"] = server.answers[rs.LIST]
    server.answers[rs.LIST] = "/elsewhere"
    assert notice.latest(server.source).version == "1.5.0"
    assert all(headers["user-agent"] == "Omphys" for _, headers in server.requests)
    server.answers[rs.LIST] = "http://127.0.0.1:9/list"
    with pytest.raises(notice.UnreachableError, match="not an https address"):
        notice.latest(server.source)


def test_no_list_an_error_and_a_huge_answer(server: Any) -> None:
    server.answers[rs.LIST] = 404
    with pytest.raises(notice.NoListError):
        notice.latest(server.source)
    server.answers[rs.LIST] = 503
    with pytest.raises(notice.UnreachableError, match="503"):
        notice.latest(server.source)
    server.answers[rs.LIST] = b" " * 5_000_000
    with pytest.raises(notice.UnreachableError, match="too large"):
        notice.latest(server.source)


def test_a_slow_server_is_given_up_in_time(server: Any) -> None:
    server.drip = 0.05  # it never stops for long, and would take a minute
    start = time.monotonic()
    with pytest.raises(notice.UnreachableError, match="no answer"):
        notice.latest(server.source, timeout=0.5)
    assert time.monotonic() - start < 5


def test_without_a_network_or_with_a_server_that_nobody_vouches_for(server: Any) -> None:
    unknown = replace(server.source, tls=ssl.create_default_context())
    with pytest.raises(notice.UnreachableError, match=r"(?i)certificate"):
        notice.latest(unknown)
    assert not server.requests
    nowhere = replace(server.source, address="https://127.0.0.1:1/list")
    with pytest.raises(notice.UnreachableError):
        notice.latest(nowhere)


def test_without_a_key_nothing_is_asked(server: Any) -> None:
    with pytest.raises(notice.NoKeyError):
        notice.latest(replace(server.source, keys=()))
    assert not server.requests


@pytest.mark.parametrize(("module", "others"), [(notice, {"cryptography"}), (versions, set())])
def test_the_notice_can_be_taken_by_another_program(module: ModuleType, others: set[str]) -> None:
    """It and the comparison import the standard library and cryptography, nothing of Omphys."""
    tree = ast.parse(Path(str(module.__file__)).read_text(encoding="utf-8"))
    names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {str(n.module) for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert {n.split(".")[0] for n in names} - sys.stdlib_module_names == others


def test_the_package_has_one_rule_to_compare_versions() -> None:
    assert old_versions.is_older is is_older
    assert is_older("1.4.0", "1.4.0+local") and is_older("1.5.0rc1", "1.5.0rc2")


# ------------------------------------------------------------------ how it was installed
def _package(folder: Path, name: str, tool: str = "pip", origin: object = None) -> None:
    info = folder / f"{name.replace('-', '_')}-1.4.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.4.0\n")
    (info / "INSTALLER").write_text(f"{tool}\n")
    if origin is not None:
        (info / "direct_url.json").write_text(json.dumps(origin))


def _look(folder: Path) -> Installed:
    return installed.look(folder, metadata.distributions(path=[str(folder)]))


@pytest.mark.parametrize(
    ("tool", "file", "way", "command"),
    [
        ("pip", "", Way.PIP, "python -m pip install --upgrade omphys omphys-gui"),
        ("uv", "", Way.UV, "uv pip install --upgrade omphys omphys-gui"),
        ("conda", "", Way.CONDA, "conda update --channel conda-forge omphys omphys-gui"),
        ("uv", "uv-receipt.toml", Way.UV_TOOL, "uv tool upgrade omphys-gui"),
        ("pip", "pipx_metadata.json", Way.PIPX, "pipx upgrade --include-injected omphys-gui"),
        ("pip", "share/omphys/licences.md", Way.INSTALLER, ""),
        ("apt", "", Way.UNKNOWN, ""),
    ],
)
def test_the_command_of_each_way_of_installing(
    tmp_path: Path, tool: str, file: str, way: Way, command: str
) -> None:
    for name in ("omphys-gui", "omphys", "numpy", "omphysics"):
        _package(tmp_path, name, tool)
    if file:
        (tmp_path / file).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / file).touch()
    found = _look(tmp_path)
    assert (found.way, found.command) == (way, command)


@pytest.mark.parametrize(
    ("origin", "way"),
    [
        ({"url": "file:///o", "dir_info": {"editable": True}}, Way.SOURCE),
        ({"url": "https://g", "vcs_info": {"vcs": "git"}}, Way.SOURCE),
        ({"url": "file:///o.whl", "archive_info": {}}, Way.PIP),
    ],
)
def test_a_checkout_is_told_from_a_package(tmp_path: Path, origin: object, way: Way) -> None:
    _package(tmp_path, "omphys-gui", origin=origin)
    assert _look(tmp_path).way is way


def test_without_a_package_it_runs_from_its_source(tmp_path: Path) -> None:
    assert _look(tmp_path).way is Way.SOURCE


@pytest.mark.parametrize("platform", ["linux-64", "osx-arm64", "win-64"])
def test_every_installer_leaves_the_file_it_is_known_by(platform: str) -> None:
    make_construct = _load(
        "omphys_make_construct_update", ROOT / "installer" / "constructor" / "make_construct.py"
    )
    files = make_construct.construct("1.5.0", ["omphys-1.5.0.whl"], platform)["extra_files"]
    placed = {place for each in files for place in each.values()}
    assert installed.INSTALLER_FILE.as_posix() in placed


def test_the_names_of_the_systems(monkeypatch: pytest.MonkeyPatch) -> None:
    for system, machine, name in (
        ("Windows", "AMD64", "windows-x86_64"),
        ("Linux", "x86_64", "linux-x86_64"),
        ("Darwin", "arm64", "macos-arm64"),
    ):
        monkeypatch.setattr(installed.platform, "system", lambda system=system: system)
        monkeypatch.setattr(installed.platform, "machine", lambda machine=machine: machine)
        assert installed.this_system() == name
