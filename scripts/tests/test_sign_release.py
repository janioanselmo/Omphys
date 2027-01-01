"""Tests of the author's command: keys, the checks of a draft, signing and publishing.

GitHub, git and PyPI are replaced by an object in memory; every key is made in the test.
"""

import hashlib
import json
import re
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

# Only the author's command needs it: the FEM environments do not have it, `uv sync` installs it.
pytest.importorskip("cryptography")

import sign_release  # noqa: E402
import update_list  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402
from update_list import LIST_NAME, SIGNATURE_NAME, ListError  # noqa: E402

VERSION = "1.5.0"
TAG = f"v{VERSION}"
COMMIT = "c" * 40
PASSWORD = "only for this test"


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FakeGitHub:
    """What the command sees of GitHub, git and PyPI, and what it did."""

    def __init__(self) -> None:
        self.files = {name: name.encode() for name in update_list.release_files(VERSION)}
        sizes = {
            item.name: (len(self.files[item.name]), _digest(self.files[item.name]), 5000)
            for item in update_list.installers(VERSION)
        }
        self.files[LIST_NAME] = update_list.write_list(update_list.make_list(VERSION, sizes))
        self.attested = {_digest(data) for data in self.files.values()}
        self.pypi = dict(self.files)
        self.releases = [TAG, "v1.4.0"]
        self.latest = "v1.4.0"
        self.draft = True
        self.prerelease = "rc" in VERSION
        self.immutable = True
        self.conclusion = "success"
        self.in_main = True
        self.tag_moved = False
        self.downloads: list[str] = []
        self.commands: list[tuple[str, ...]] = []
        self.on_upload: Callable[[str], None] = lambda _name: None

    def run(self, *command: str) -> str:
        self.commands.append(command)
        match command:
            case ("git", "fetch", *_):
                if self.tag_moved:
                    raise ListError("would clobber existing tag")
                return ""
            case ("git", "rev-parse", *_):
                return f"{COMMIT}\n"
            case ("git", "merge-base", *_):
                if not self.in_main:
                    raise ListError("")
                return ""
            case ("git", "log", *_):
                return "ccccccc 2027-01-15 chore(release): 1.5.0\n"
            case ("gh", "run", "list", *_):
                item = {"headSha": COMMIT, "status": "completed", "url": "https://x"}
                return json.dumps([{**item, "conclusion": self.conclusion}])
            case ("gh", "api", address):
                if address.endswith("immutable-releases"):
                    return json.dumps({"enabled": self.immutable})
                return json.dumps({"tag_name": self.latest})
            case ("gh", "attestation", "verify", path, *options):
                assert options[options.index("--source-digest") + 1] == COMMIT
                assert options[options.index("--source-ref") + 1] == f"refs/tags/{TAG}"
                if _digest(Path(path).read_bytes()) not in self.attested:
                    raise ListError("no attestations found")
                return ""
            case ("gh", "release", action, *options):
                return self.release(action, options)
        raise AssertionError(command)

    def release(self, action: str, options: list[str]) -> str:
        if action == "list":
            return json.dumps([{"tagName": tag, "isDraft": tag == TAG} for tag in self.releases])
        assert options[0] == TAG
        if action == "view":
            listed = [
                {"name": name, "digest": f"sha256:{_digest(data)}", "state": "uploaded"}
                for name, data in self.files.items()
            ]
            state = {"isDraft": self.draft, "isImmutable": self.immutable and not self.draft}
            state["isPrerelease"] = self.prerelease
            return json.dumps({**state, "assets": listed, "url": "https://x"})
        if action == "download":
            name = options[options.index("--pattern") + 1]
            folder = Path(options[options.index("--dir") + 1])
            self.downloads.append(name)
            (folder / name).write_bytes(self.files[name])
        elif action == "upload":
            assert self.draft
            path = Path(options[1])
            self.files[path.name] = path.read_bytes()
            self.on_upload(path.name)
        elif action == "edit":
            assert "--draft=false" in options
            self.draft = False
            self.prerelease = "--prerelease=true" in options
            if "--latest=true" in options:
                self.latest = TAG
        else:
            raise AssertionError(action)
        return ""

    def fetch(self, address: str) -> bytes:
        if address.startswith("https://pypi.org/pypi/"):
            package = address.split("/")[4]
            urls = [
                {"filename": name, "digests": {"sha256": _digest(self.pypi[name])}}
                for name in update_list.distributions(VERSION)[package]
            ]
            return json.dumps({"urls": urls}).encode()
        assert not self.draft
        return self.files[address.rpartition("/")[2]]


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    return _github(monkeypatch)


def _github(monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    fake = FakeGitHub()
    monkeypatch.setattr(sign_release, "run", fake.run)
    monkeypatch.setattr(sign_release, "fetch", fake.fetch)
    monkeypatch.setattr(sign_release.time, "sleep", lambda _seconds: None)
    return fake


@pytest.fixture
def keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """Two new keys with a password, whose public halves are the ones of the program."""
    folder = tmp_path / "keys"
    folder.mkdir()
    monkeypatch.setattr(sign_release.getpass, "getpass", lambda _prompt: PASSWORD)
    paths = {name: sign_release.new_key(name, folder) for name in sign_release.KEY_NAMES}
    texts = {
        name: sign_release.public_text(sign_release.load_private_key(path).public_key())
        for name, path in paths.items()
    }
    (tmp_path / "public.json").write_text(json.dumps(texts), encoding="utf-8")
    monkeypatch.setattr(sign_release, "KEYS_FILE", tmp_path / "public.json")
    return paths


@pytest.fixture
def answer(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """What the author types to confirm; the version, unless a test changes it."""
    typed = [VERSION]
    monkeypatch.setattr("builtins.input", lambda _prompt: typed[0])
    yield typed


def _publish(key: Path, folder: Path, corrects: str = "no") -> int:
    options = ["--key", str(key), "--corrects-results", corrects, "--folder", str(folder)]
    return sign_release.main(["publish", VERSION, *options])


# ------------------------------------------------------------------------------------------ keys
def test_a_new_key_has_a_password_and_is_never_replaced(keys: dict[str, Path]) -> None:
    text = keys["main"].read_text(encoding="ascii")
    assert "BEGIN ENCRYPTED PRIVATE KEY" in text
    with pytest.raises(ListError, match="not replaced"):
        sign_release.new_key("main", keys["main"].parent)
    assert keys["main"].read_text(encoding="ascii") == text


def test_a_key_is_not_made_inside_a_repository(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / "deep").mkdir()
    with pytest.raises(ListError, match="inside a git repository"):
        sign_release.new_key("main", tmp_path / "deep")


@pytest.mark.parametrize(
    ("typed", "message"), [(["short"], "at least"), ([PASSWORD, f"{PASSWORD}!"], "differ")]
)
def test_a_key_needs_a_good_password_typed_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, typed: list[str], message: str
) -> None:
    monkeypatch.setattr(sign_release.getpass, "getpass", lambda _prompt: typed.pop(0))
    with pytest.raises(ListError, match=message):
        sign_release.new_key("main", tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_check_key_says_which_key_it_is(
    keys: dict[str, Path], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert sign_release.main(["check-key", str(keys["reserve"])]) == 0
    assert "the reserve key" in capsys.readouterr().out
    monkeypatch.setattr(sign_release.getpass, "getpass", lambda _prompt: "another password")
    assert sign_release.main(["check-key", str(keys["reserve"])]) == 1
    assert "wrong password" in capsys.readouterr().err


def test_both_public_keys_are_needed(tmp_path: Path) -> None:
    text = sign_release.public_text(Ed25519PrivateKey.generate().public_key())
    path = tmp_path / "keys.json"
    path.write_text(json.dumps({"main": text, "reserve": None}), encoding="utf-8")
    with pytest.raises(ListError, match="no reserve public key"):
        sign_release.load_public_keys(path)
    path.write_text(json.dumps({"main": text, "reserve": text}), encoding="utf-8")
    with pytest.raises(ListError, match="the same"):
        sign_release.load_public_keys(path)


# ------------------------------------------------------------------------------------ publishing
@pytest.mark.parametrize("name", sign_release.KEY_NAMES)
@pytest.mark.usefixtures("answer")
def test_publish_signs_and_publishes(
    github: FakeGitHub, keys: dict[str, Path], tmp_path: Path, name: str
) -> None:
    assert _publish(keys[name], tmp_path, "yes") == 0
    assert not github.draft
    assert github.latest == TAG
    public = sign_release.load_public_keys()
    data = github.files[LIST_NAME]
    assert sign_release.signed_by(data, github.files[SIGNATURE_NAME], public) == name
    content = update_list.read_list(data)
    assert content["corrects_results"] is True
    # Nothing else of the workflow's list changed.
    workflow = update_list.write_list(sign_release.unsigned(content))
    assert _digest(workflow) in github.attested
    assert sign_release.main(["verify", VERSION]) == 0


@pytest.mark.usefixtures("answer")
def test_a_correction_of_an_older_series_does_not_become_the_latest(
    github: FakeGitHub, keys: dict[str, Path], tmp_path: Path
) -> None:
    github.latest = "v1.10.0"
    assert _publish(keys["main"], tmp_path) == 0
    assert github.latest == "v1.10.0"
    assert not github.draft


@pytest.mark.parametrize("marked", [True, False])
def test_a_candidate_is_a_pre_release_and_never_the_latest(
    keys: dict[str, Path],
    answer: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    marked: bool,
) -> None:
    """Also if the draft was not marked as one, and with 2.0.0rc1 the highest number."""
    monkeypatch.setattr(sys.modules[__name__], "VERSION", "2.0.0rc1")
    monkeypatch.setattr(sys.modules[__name__], "TAG", "v2.0.0rc1")
    answer[0] = "2.0.0rc1"
    github = _github(monkeypatch)
    github.prerelease = marked
    assert _publish(keys["main"], tmp_path) == 0
    assert not github.draft and github.prerelease
    assert github.latest == "v1.4.0"
    assert "no interface offers it" in capsys.readouterr().out
    assert update_list.read_list(github.files[LIST_NAME])["version"] == "2.0.0rc1"
    # What a mistake by hand on the page of the release would do.
    github.prerelease = False
    assert sign_release.main(["verify", "2.0.0rc1"]) == 1
    assert "as a final version" in capsys.readouterr().err


def _nothing_published(github: FakeGitHub, before: dict[str, bytes]) -> bool:
    return github.draft and github.files == before


def _change(**attributes: Any) -> Callable[[FakeGitHub], None]:
    def change(fake: FakeGitHub) -> None:
        for name, value in attributes.items():
            setattr(fake, name, value)

    return change


def _exchange_installer(fake: FakeGitHub) -> None:
    fake.files[update_list.installers(VERSION)[3].name] = b"something else"


def _exchange_sizes(fake: FakeGitHub) -> None:
    fake.files[LIST_NAME] = fake.files[LIST_NAME].replace(b"5000", b"5001")


def _without(name: str) -> Callable[[FakeGitHub], None]:
    def change(fake: FakeGitHub) -> None:
        del fake.files[name]

    return change


def _exchange_on_pypi(fake: FakeGitHub) -> None:
    fake.pypi["omphys_heat-1.5.0.tar.gz"] = b"another build"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (_change(conclusion="failure"), "has not ended well"),
        (_change(in_main=False), "is not in main"),
        (_change(tag_moved=True), "clobber"),
        (_change(immutable=False), "release immutability"),
        (_change(releases=[TAG, TAG]), "2 releases or drafts"),
        (_change(releases=[]), "0 releases or drafts"),
        (_exchange_installer, "no attestations"),
        (_exchange_sizes, "no attestations"),
        (_without(f"Omphys-{VERSION}-MacOSX-arm64.sh"), "the draft lacks"),
        (_without(LIST_NAME), "the draft lost"),
        (lambda fake: fake.files.update({"surprise.exe": b"?"}), r"surprise\.exe"),
        (_exchange_on_pypi, "on PyPI is not"),
    ],
)
@pytest.mark.usefixtures("answer")
def test_a_wrong_draft_is_neither_signed_nor_published(
    github: FakeGitHub,
    keys: dict[str, Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    change: Callable[[FakeGitHub], None],
    message: str,
) -> None:
    change(github)
    before = dict(github.files)
    assert _publish(keys["main"], tmp_path) == 1
    assert re.search(message, capsys.readouterr().err)
    assert _nothing_published(github, before)


def test_nothing_happens_without_the_confirmation(
    github: FakeGitHub, keys: dict[str, Path], tmp_path: Path, answer: list[str]
) -> None:
    answer[0] = "yes"
    before = dict(github.files)
    assert _publish(keys["main"], tmp_path) == 1
    assert _nothing_published(github, before)


@pytest.mark.usefixtures("answer")
def test_a_key_the_program_does_not_know_is_refused(
    github: FakeGitHub, keys: dict[str, Path], tmp_path: Path
) -> None:
    folder = tmp_path / "others"
    folder.mkdir()
    before = dict(github.files)
    assert _publish(sign_release.new_key("main", folder), tmp_path) == 1
    assert _nothing_published(github, before)
    assert github.commands == []  # refused before anything was asked of GitHub


@pytest.mark.usefixtures("answer")
def test_a_draft_changed_after_the_checks_is_not_published(
    github: FakeGitHub, keys: dict[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def exchange(name: str) -> None:
        if name == LIST_NAME:
            _exchange_installer(github)

    github.on_upload = exchange
    assert _publish(keys["main"], tmp_path) == 1
    assert "the draft changed" in capsys.readouterr().err
    assert github.draft


@pytest.mark.usefixtures("answer")
def test_an_attempt_that_stopped_after_the_list_goes_on_from_there(
    github: FakeGitHub, keys: dict[str, Path], tmp_path: Path
) -> None:
    def stop(name: str) -> None:
        if name == LIST_NAME:
            raise ListError("the network is gone")

    github.on_upload = stop
    assert _publish(keys["main"], tmp_path) == 1
    assert github.draft
    assert SIGNATURE_NAME in github.files
    github.on_upload = lambda _name: None
    github.downloads.clear()
    assert _publish(keys["main"], tmp_path) == 0
    assert set(github.downloads) == {LIST_NAME, SIGNATURE_NAME}  # the installers were kept


@pytest.mark.usefixtures("answer")
def test_a_published_release_is_not_published_again(
    github: FakeGitHub, keys: dict[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _publish(keys["main"], tmp_path) == 0
    assert _publish(keys["main"], tmp_path) == 1
    assert "already published" in capsys.readouterr().err


@pytest.mark.usefixtures("answer")
def test_verify_refuses_a_file_exchanged_after_publication(
    github: FakeGitHub, keys: dict[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _publish(keys["main"], tmp_path) == 0
    _exchange_installer(github)
    assert sign_release.main(["verify", VERSION]) == 1
    assert "is not the file of the signed list" in capsys.readouterr().err
