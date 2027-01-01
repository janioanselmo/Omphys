"""Tests of the list of a release: its format, its test files and the assembling of a release.

``data/update-list`` is for any program that reads such a list, in any language: ``cases.json``
says, for each list and signature file, what a reader must answer. The files are written again by
running this file (``uv run python scripts/tests/test_update_list.py``), and a test compares them.
"""

import base64
import hashlib
import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path
from typing import Any

import pytest
import yaml

SCRIPTS = Path(__file__).resolve().parent.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

# Only the author's command needs it: the FEM environments do not have it, `uv sync` installs it.
pytest.importorskip("cryptography")

import sign_release  # noqa: E402
import update_list  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402
from update_list import ListError  # noqa: E402

DATA = Path(__file__).resolve().parent / "data" / "update-list"
WORKFLOWS = SCRIPTS.parent / ".github" / "workflows"
VERSION = "1.5.0"

# The private keys of the examples of RFC 8032, section 7.1: known to everybody, only for tests.
SEEDS = {
    "main": "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
    "reserve": "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
    "other": "c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
}
KEYS = {
    name: Ed25519PrivateKey.from_private_bytes(bytes.fromhex(seed)) for name, seed in SEEDS.items()
}


def example() -> dict[str, Any]:
    """A signed list's content, of a version that does not exist."""
    sizes = {
        item.name: (1000 + n, hashlib.sha256(item.name.encode()).hexdigest(), 3000 + n)
        for n, item in enumerate(update_list.installers(VERSION))
    }
    content = update_list.make_list(VERSION, sizes)
    return {**content, "date": "2027-01-15", "corrects_results": False}


def _changed(**fields: Any) -> bytes:
    return update_list.write_list({**example(), **fields})


def _changed_file(**fields: Any) -> bytes:
    files = example()["files"]
    return _changed(files=[{**files[0], **fields}, *files[1:]])


def vectors() -> dict[str, bytes]:
    """Every file of ``data/update-list`` but ``.gitattributes``, by name."""
    good = update_list.write_list(example())
    text = good.decode()
    extra = {**example(), "later": "a field a later version may add"}
    twice = text.replace('"format": 1,', '"format": 1,\n  "version": "9.9.9",').encode()

    def sign(data: bytes, key: str = "main") -> bytes:
        return update_list.write_signature(KEYS[key].sign(data))

    cases: list[tuple[str, str, bytes, bytes]] = [
        ("valid", "accept", good, sign(good)),
        ("valid-reserve-key", "accept", good, sign(good, "reserve")),
        ("valid-unknown-field", "accept", update_list.write_list(extra), b""),
        ("valid-corrects-results", "accept", _changed(corrects_results=True), b""),
        ("other-key", "bad-signature", good, sign(good, "other")),
        ("one-byte-changed", "bad-signature", good.replace(b"1.5.0", b"1.5.1", 1), sign(good)),
        ("windows-line-ends", "bad-signature", good.replace(b"\n", b"\r\n"), sign(good)),
        ("same-content-other-spaces", "bad-signature", json.dumps(example()).encode(), sign(good)),
        ("signature-cut", "bad-signature", good, sign(good)[:-9] + b"\n"),
        ("signature-empty", "bad-signature", good, b"\n"),
        ("signature-not-base64", "bad-signature", good, b"*" * 88 + b"\n"),
        ("signature-without-line-feed", "bad-signature", good, sign(good)[:-1]),
        ("later-format", "bad-list", _changed(format=2), b""),
        ("format-true", "bad-list", _changed(format=True), b""),
        ("other-program", "bad-list", _changed(program="another"), b""),
        ("not-filled-in", "bad-list", _changed(date=None, corrects_results=None), b""),
        ("date-that-does-not-exist", "bad-list", _changed(date="2027-02-30"), b""),
        ("version-with-two-numbers", "bad-list", _changed(version="1.5"), b""),
        ("version-with-leading-zero", "bad-list", _changed(version="1.05.0"), b""),
        ("no-files", "bad-list", _changed(files=[]), b""),
        ("name-with-folder", "bad-list", _changed_file(name="../Omphys.exe"), b""),
        ("address-without-tls", "bad-list", _changed_file(url="http://example.org/a"), b""),
        ("sha256-in-capitals", "bad-list", _changed_file(sha256="A" * 64), b""),
        ("size-as-text", "bad-list", _changed_file(size="1000"), b""),
        ("size-negative", "bad-list", _changed_file(size=-1), b""),
        ("not-json", "bad-list", b"<html></html>\n", b""),
        ("key-written-twice", "bad-list", twice, b""),
    ]
    files: dict[str, bytes] = {}
    index = []
    for name, answer, data, signature in cases:
        files[f"{name}.json"] = data
        files[f"{name}.json.sig"] = signature or sign(data)
        index.append({"name": name, "list": f"{name}.json", "answer": answer})
    described = {
        "about": (
            "Test files of omphys-update.json. For each case, check <list>.sig against <list> "
            "with either public key (Ed25519, raw 32 bytes in base64), then the content. answer: "
            "accept, bad-signature (stop before reading the list) or bad-list (the signature is "
            "right and the content is refused). The keys are those of RFC 8032, section 7.1: "
            "never accept them in a program."
        ),
        "public_keys": {
            name: sign_release.public_text(KEYS[name].public_key()) for name in ("main", "reserve")
        },
        "cases": index,
    }
    files["cases.json"] = (json.dumps(described, indent=2) + "\n").encode()
    return files


def test_test_files_are_the_ones_described_here() -> None:
    present = {p.name: p.read_bytes() for p in DATA.iterdir() if p.name != ".gitattributes"}
    assert present == vectors()


@pytest.mark.parametrize(
    "case", json.loads(vectors()["cases.json"])["cases"], ids=lambda case: str(case["name"])
)
def test_each_case_is_answered_as_it_says(case: dict[str, str]) -> None:
    keys = {name: KEYS[name].public_key() for name in ("main", "reserve")}
    data = (DATA / case["list"]).read_bytes()
    signature = (DATA / f"{case['list']}.sig").read_bytes()
    answer = "accept"
    try:
        sign_release.signed_by(data, signature, keys)
        try:
            update_list.read_list(data)
        except ListError:
            answer = "bad-list"
    except ListError:
        answer = "bad-signature"
    assert answer == case["answer"]


def test_the_list_is_written_the_same_way_every_time() -> None:
    data = update_list.write_list(example())
    assert update_list.write_list(update_list.read_list(data)) == data


# ---------------------------------------------------------------------------------- assembling
def _wsl(path: Path) -> None:
    with tarfile.open(path, "w:gz") as archive:
        for name, size in (("etc/one", 1), ("etc/two", 5000)):
            entry = tarfile.TarInfo(name)
            entry.size = size
            archive.addfile(entry, io.BytesIO(b"x" * size))
        folder = tarfile.TarInfo("home")
        folder.type = tarfile.DIRTYPE
        archive.addfile(folder)


@pytest.fixture
def built(tmp_path: Path) -> Path:
    """The run artifacts of a release, small and invented, in one folder."""
    return _build(tmp_path / "release", VERSION)


def _build(folder: Path, version: str) -> Path:
    folder.mkdir()
    programs = update_list.installers(version)
    for names in update_list.distributions(version).values():
        for name in names:
            (folder / name).write_bytes(name.encode())
    for program in programs:
        (folder / program.name).write_bytes(program.name.encode())
        (folder / program.inventory).write_bytes(b"licences\n")
        if program.part == "engine":
            _wsl(folder / program.name)
        else:
            (folder / program.size_file).write_bytes(b"123456\r\n")
        lines = update_list.checksum_lines(folder, (program.name, program.inventory))
        (folder / program.partial_sums).write_bytes(lines.encode())
    return folder


def test_assemble_writes_what_goes_with_the_files(built: Path, tmp_path: Path) -> None:
    out = tmp_path / "lists"
    assert update_list.main(["assemble", str(built), str(out), "--version", f"v{VERSION}"]) == 0
    content = update_list.read_list((out / update_list.LIST_NAME).read_bytes(), signed=False)
    assert [entry["installed_size"] for entry in content["files"]] == [
        (2 + 3 + 1) * 4096,
        *[123456] * 3,
    ]
    for entry in content["files"]:
        assert entry["sha256"] == update_list.file_sha256(built / entry["name"])
        assert entry["size"] == (built / entry["name"]).stat().st_size
    lines = (out / update_list.CHECKSUMS_NAME).read_text(encoding="utf-8").splitlines()
    names = {line[66:] for line in lines}
    assert names == {*update_list.release_files(VERSION), update_list.LIST_NAME}
    assert all(update_list.file_sha256(built / line[66:]) == line[:64] for line in lines)
    sums = (out / update_list.sums_name(VERSION)).read_text(encoding="utf-8")
    assert len(sums.splitlines()) == 8  # the four installers and their inventories
    assert "\r" not in sums
    notes = (out / update_list.NOTES_NAME).read_text(encoding="utf-8")
    assert update_list.file_sha256(built / update_list.WINDOWS_SCRIPT) in notes


@pytest.mark.parametrize("program", range(4))
def test_assemble_refuses_a_missing_installer(built: Path, tmp_path: Path, program: int) -> None:
    (built / update_list.installers(VERSION)[program].name).unlink()
    with pytest.raises(ListError, match="missing"):
        update_list.assemble(built, tmp_path / "lists", VERSION)
    assert not (tmp_path / "lists").exists()


def test_assemble_refuses_a_damaged_or_unknown_file(built: Path, tmp_path: Path) -> None:
    program = built / update_list.installers(VERSION)[3].name
    good = program.read_bytes()
    program.write_bytes(b"another")
    with pytest.raises(ListError, match="is not the file of"):
        update_list.assemble(built, tmp_path / "lists", VERSION)
    program.write_bytes(good)
    (built / "surprise.exe").write_bytes(b"?")
    with pytest.raises(ListError, match=r"not expected: surprise\.exe"):
        update_list.assemble(built, tmp_path / "lists", VERSION)


@pytest.mark.parametrize("version", ["2.0.0rc1", "2.0.0rc12"])
def test_a_candidate_has_a_list_too(version: str) -> None:
    """Its own interface reads it, to install the engine of the same version."""
    assert update_list.read_list(_changed(version=version))["version"] == version


@pytest.mark.parametrize("version", ["2.0.0-rc1", "2.0.0rc0", "2.0.0rc", "2.0.0b1", "2.0.0.dev1"])
def test_another_kind_of_version_has_none(version: str) -> None:
    with pytest.raises(ListError, match="is not X"):
        update_list.read_list(_changed(version=version))


# -------------------------------------------------------------------------------- the workflow
def _jobs() -> dict[str, Any]:
    text = (WORKFLOWS / "release.yml").read_text(encoding="utf-8")
    return dict(yaml.safe_load(text)["jobs"])


def _before(job: str, jobs: dict[str, Any]) -> set[str]:
    needs = jobs[job].get("needs", [])
    direct = {needs} if isinstance(needs, str) else set(needs)
    return direct.union(*(_before(name, jobs) for name in direct))


def test_nothing_is_published_before_every_file_is_in_the_draft() -> None:
    jobs = _jobs()
    first = {"build", "image", "installer", "installer-macos", "installer-windows"}
    first |= {"assemble", "attest", "draft"}
    assert _before("pypi", jobs) == first
    assert _before("ghcr", jobs) == {*first, "pypi"}
    assert set(jobs) == {*first, "pypi", "ghcr"}
    # No job goes on after one that failed, nor hides its failure.
    assert not any("if" in job or "continue-on-error" in job for job in jobs.values())


def test_each_job_of_the_release_can_do_only_its_part() -> None:
    writes = {
        name: {key for key, value in (job.get("permissions") or {}).items() if value == "write"}
        for name, job in _jobs().items()
    }
    assert {name: rights for name, rights in writes.items() if rights} == {
        "attest": {"id-token", "attestations"},
        "draft": {"contents"},
        "pypi": {"id-token"},
        "ghcr": {"packages"},
    }


def test_the_workflow_makes_drafts_and_never_publishes_one() -> None:
    text = (WORKFLOWS / "release.yml").read_text(encoding="utf-8")
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert code.count("gh release create") == 1
    assert "--draft --verify-tag" in code
    assert "gh release edit" not in code
    assert "--draft=false" not in code


@pytest.mark.skipif(sys.platform != "linux", reason="runs the script of a job of Ubuntu")
@pytest.mark.parametrize(
    ("state", "version"),
    [("", VERSION), ("true", VERSION), ("false", VERSION), ("", "2.0.0rc1")],
)
def test_the_script_of_the_draft(tmp_path: Path, state: str, version: str) -> None:
    tag = f"v{version}"
    built = _build(tmp_path / "release", version)
    update_list.assemble(built, tmp_path / "lists", version)
    for name in (update_list.LIST_NAME, update_list.WINDOWS_SCRIPT):
        (built / name).unlink()  # they come in the artifact release-lists
    stub = tmp_path / "bin" / "gh"
    stub.parent.mkdir()
    stub.write_text(
        "#!/bin/sh\n"
        'printf "%s\\n" "$*" >> "$LOG"\n'
        'case "$1 $2" in "release list") printf "%s" "$STATE" ;; "api "*) echo changes ;; esac\n',
        encoding="utf-8",
    )
    stub.chmod(0o755)
    environment = {
        "PATH": f"{stub.parent}:/usr/bin:/bin",
        "LOG": str(tmp_path / "log"),
        "STATE": state,
        "TAG": tag,
        "REPOSITORY": "owner/name",
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
    }
    script = _jobs()["draft"]["steps"][-1]["run"]
    done = subprocess.run(
        ["bash", "-e", "-c", script],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert (tmp_path / "log").exists(), done.stderr
    calls = (tmp_path / "log").read_text(encoding="utf-8").splitlines()
    if state == "false":
        assert done.returncode == 1
        assert len(calls) == 1
        return
    assert done.returncode == 0, done.stderr
    assert any(call.startswith("release delete") for call in calls) == (state == "true")
    created = calls[-1].split()
    assert created[:3] == ["release", "create", tag]
    assert ("--prerelease" in created) == ("rc" in tag)
    files = {*update_list.release_files(version), update_list.LIST_NAME}
    assert set(created[3 : 3 + len(files)]) == files
    assert "--draft" in created
    notes = (tmp_path / "notes.md").read_text(encoding="utf-8")
    assert notes.startswith("changes\n\n### Windows installer\n")


def test_the_installers_measure_the_space_they_take() -> None:
    windows = (WORKFLOWS / "installer-windows.yml").read_text(encoding="utf-8")
    assert "Omphys-GUI-$env:VERSION-Windows-x86_64-installed-bytes.txt" in windows
    others = (WORKFLOWS / "installer.yml").read_text(encoding="utf-8")
    assert "Omphys-$VERSION-$SUFFIX-installed-bytes.txt" in others


def test_the_keys_of_the_tests_are_not_the_ones_of_the_program() -> None:
    texts = json.loads(sign_release.KEYS_FILE.read_text(encoding="utf-8"))
    assert set(texts) == set(sign_release.KEY_NAMES)
    known = {sign_release.public_text(key.public_key()) for key in KEYS.values()}
    written = [text for text in texts.values() if text is not None]
    assert not known.intersection(written)
    assert all(len(base64.b64decode(text, validate=True)) == 32 for text in written)


if __name__ == "__main__":
    DATA.mkdir(parents=True, exist_ok=True)
    for old in DATA.glob("*.json*"):
        old.unlink()
    for file_name, file_data in vectors().items():
        (DATA / file_name).write_bytes(file_data)
