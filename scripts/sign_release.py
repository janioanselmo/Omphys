"""Check the draft of a release, sign its list with the author's key and publish it (ADR 0074).

The release workflow leaves a draft with every file. This command, run by the author on his own
PC, checks the files, signs ``omphys-update.json`` with Ed25519 and publishes the release, after
which nothing of it can change. The steps, and what to do if one fails, are in
``docs/how-to/maintain-and-update.md``.

Usage (from the repository root, with ``gh`` signed in)::

    uv run python scripts/sign_release.py new-key main --folder <folder>     # once, and "reserve"
    uv run python scripts/sign_release.py check-key <key-file>   # the password and the copy work
    uv run python scripts/sign_release.py check 1.5.0            # everything but the signature
    uv run python scripts/sign_release.py publish 1.5.0 --key <key-file> --corrects-results no
    uv run python scripts/sign_release.py verify 1.5.0           # what a user gets, afterwards

The private keys never enter the repository nor GitHub. The two public ones are in
``scripts/update_keys.json``; either is accepted, so the reserve replaces a lost main key.
"""

from __future__ import annotations

import argparse
import base64
import datetime
import getpass
import json
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

import release
import update_list
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import (
    BestAvailableEncryption,
    Encoding,
    PrivateFormat,
    PublicFormat,
    load_pem_private_key,
)
from update_list import LIST_NAME, REPOSITORY, SIGNATURE_NAME, ListError

KEYS_FILE = Path(__file__).resolve().parent / "update_keys.json"
KEY_NAMES = ("main", "reserve")
WORKFLOW = "release.yml"
SHORTEST_PASSWORD = 12
Keys = dict[str, Ed25519PublicKey]


# ------------------------------------------------------------------------------------------ keys
def public_text(key: Ed25519PublicKey) -> str:
    """Return a public key as written in ``update_keys.json``: its 32 bytes in base64."""
    return base64.b64encode(key.public_bytes(Encoding.Raw, PublicFormat.Raw)).decode("ascii")


def load_public_keys(path: Path | None = None) -> Keys:
    """Read the two public keys; both must be there and differ."""
    texts = json.loads((path or KEYS_FILE).read_text(encoding="utf-8"))
    missing = [name for name in KEY_NAMES if not texts.get(name)]
    if missing:
        msg = f"no {' and no '.join(missing)} public key in scripts/update_keys.json (see new-key)"
        raise ListError(msg)
    if texts["main"] == texts["reserve"]:
        msg = "the main and the reserve public keys are the same"
        raise ListError(msg)
    try:
        return {
            name: Ed25519PublicKey.from_public_bytes(base64.b64decode(texts[name], validate=True))
            for name in KEY_NAMES
        }
    except ValueError as error:
        msg = f"scripts/update_keys.json has something that is not an Ed25519 public key: {error}"
        raise ListError(msg) from error


def signed_by(data: bytes, signature_file: bytes, keys: Keys) -> str:
    """Return the name of the key that signed these exact bytes, or raise ``ListError``."""
    signature = update_list.read_signature(signature_file)
    for name, key in keys.items():
        try:
            key.verify(signature, data)
        except InvalidSignature:
            continue
        return name
    msg = "the signature of the list is not of any of the public keys"
    raise ListError(msg)


def load_private_key(path: Path) -> Ed25519PrivateKey:
    """Read a private key, asking its password in the terminal."""
    data = path.read_bytes()
    if b"BEGIN ENCRYPTED PRIVATE KEY" not in data:
        msg = f"{path} is not a private key with a password"
        raise ListError(msg)
    try:
        key = load_pem_private_key(data, getpass.getpass(f"Password of {path.name}: ").encode())
    except ValueError as error:
        msg = f"{path.name} did not open: wrong password or damaged file"
        raise ListError(msg) from error
    if not isinstance(key, Ed25519PrivateKey):
        msg = f"{path.name} is not an Ed25519 key"
        raise ListError(msg)
    return key


def key_name(key: Ed25519PrivateKey, keys: Keys) -> str:
    """Return which of the public keys is the other half of ``key``."""
    for name, public in keys.items():
        if public_text(public) == public_text(key.public_key()):
            return name
    msg = "this private key is of neither public key in scripts/update_keys.json"
    raise ListError(msg)


def new_key(name: str, folder: Path) -> Path:
    """Make a private key with a password in ``folder`` and print its public half."""
    folder = folder.resolve()
    if not folder.is_dir():
        msg = f"{folder} is not a folder"
        raise ListError(msg)
    if any((parent / ".git").exists() for parent in (folder, *folder.parents)):
        msg = f"{folder} is inside a git repository: a private key never goes there"
        raise ListError(msg)
    path = folder / f"omphys-update-{name}.key.pem"
    if path.exists():
        msg = f"{path} already exists and is not replaced"
        raise ListError(msg)
    password = getpass.getpass(f"New password of the {name} key: ")
    if len(password) < SHORTEST_PASSWORD:
        msg = f"the password needs at least {SHORTEST_PASSWORD} characters"
        raise ListError(msg)
    if getpass.getpass("Again: ") != password:
        msg = "the two passwords differ"
        raise ListError(msg)
    key = Ed25519PrivateKey.generate()
    encryption = BestAvailableEncryption(password.encode())
    data = key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, encryption)
    with path.open("xb") as stream:
        path.chmod(0o600)
        stream.write(data)
    print(f"Private key: {path}\nKeep it and its password secret; copy it to an offline place.")
    print("Public key, for scripts/update_keys.json (not a secret):")
    print(f'  "{name}": "{public_text(key.public_key())}"')
    return path


# --------------------------------------------------------------------------- GitHub, git and PyPI
def run(*command: str) -> str:
    """Run a program and return what it printed; ``ListError`` with its message if it fails."""
    try:
        done = subprocess.run(
            command, cwd=release.ROOT, capture_output=True, encoding="utf-8", check=False
        )
    except FileNotFoundError as error:
        msg = f"{command[0]} is not installed"
        raise ListError(msg) from error
    if done.returncode != 0:
        msg = f"{' '.join(command[:4])}...: {(done.stderr or done.stdout).strip()}"
        raise ListError(msg)
    return done.stdout


def fetch(address: str) -> bytes:
    """Download an address as anybody would, without signing in."""
    request = urllib.request.Request(address, headers={"User-Agent": "Omphys"})
    try:
        with urllib.request.urlopen(request, timeout=60) as answer:
            return bytes(answer.read())
    except (urllib.error.URLError, TimeoutError) as error:
        msg = f"{address}: {error}"
        raise ListError(msg) from error


def gh_json(*command: str) -> Any:
    """Return the JSON a ``gh`` command prints."""
    return json.loads(run("gh", *command))


def read_release(tag: str) -> dict[str, Any]:
    """Return the state of the release of ``tag``, draft or not; there must be exactly one."""
    fields = "tagName,isDraft"
    listed = gh_json("release", "list", "--repo", REPOSITORY, "--limit", "100", "--json", fields)
    count = sum(1 for item in listed if item["tagName"] == tag)
    if count != 1:
        msg = f"{count} releases or drafts of {tag} on GitHub, there must be one"
        raise ListError(msg)
    fields = "isDraft,isPrerelease,isImmutable,assets,url"
    return dict(gh_json("release", "view", tag, "--repo", REPOSITORY, "--json", fields))


def assets(state: dict[str, Any]) -> dict[str, str]:
    """Return the SHA-256 GitHub gives for each file of a release."""
    found = {}
    for asset in state["assets"]:
        if asset.get("state", "uploaded") != "uploaded":
            msg = f"{asset['name']} was not uploaded to the end"
            raise ListError(msg)
        found[asset["name"]] = str(asset.get("digest") or "").removeprefix("sha256:")
    return found


def download(tag: str, name: str, folder: Path) -> Path:
    """Download one file of the release, draft or not, over any older copy."""
    options = ("--repo", REPOSITORY, "--pattern", name, "--dir", str(folder), "--clobber")
    run("gh", "release", "download", tag, *options)
    return folder / name


def check_commit(tag: str) -> str:
    """Return the commit of the tag, the same here and on GitHub, and part of ``main``."""
    # Without "+", git refuses to move a tag this repository already has.
    run("git", "fetch", "--no-tags", "origin", f"refs/tags/{tag}:refs/tags/{tag}")
    run("git", "fetch", "--no-tags", "origin", "refs/heads/main:refs/remotes/origin/main")
    commit = run("git", "rev-parse", f"refs/tags/{tag}^{{commit}}").strip()
    try:
        run("git", "merge-base", "--is-ancestor", commit, "refs/remotes/origin/main")
    except ListError as error:
        msg = f"the commit of {tag}, {commit}, is not in main"
        raise ListError(msg) from error
    return commit


def check_run(tag: str, commit: str) -> None:
    """Check that the whole release workflow of this tag ended well (PyPI and GHCR included)."""
    options = ("--repo", REPOSITORY, "--workflow", WORKFLOW, "--branch", tag, "--event", "push")
    fields = "headSha,status,conclusion,url"
    runs = gh_json("run", "list", *options, "--json", fields)
    same = [item for item in runs if item["headSha"] == commit]
    if not same:
        msg = f"no run of {WORKFLOW} for {tag} at {commit}"
        raise ListError(msg)
    if (same[0]["status"], same[0]["conclusion"]) != ("completed", "success"):
        msg = f"the release workflow has not ended well: {same[0]['url']}"
        raise ListError(msg)


def check_immutable_setting() -> None:
    """Check that the repository makes published releases immutable."""
    if not gh_json("api", f"repos/{REPOSITORY}/immutable-releases")["enabled"]:
        msg = "turn on Settings -> General -> Releases -> Enable release immutability first"
        raise ListError(msg)


def check_attestation(path: Path, tag: str, commit: str) -> None:
    """Check that the release workflow, at this tag and commit, built this file."""
    run(
        *("gh", "attestation", "verify", str(path), "--repo", REPOSITORY),
        *("--signer-workflow", f"{REPOSITORY}/.github/workflows/{WORKFLOW}"),
        *("--source-ref", f"refs/tags/{tag}", "--source-digest", commit),
        "--deny-self-hosted-runners",
    )


def check_pypi(version: str, digests: dict[str, str]) -> None:
    """Check that PyPI has every package of this version, with the files of the release."""
    for package, names in update_list.distributions(version).items():
        answer = json.loads(fetch(f"https://pypi.org/pypi/{package}/{version}/json"))
        published = {item["filename"]: item["digests"]["sha256"] for item in answer["urls"]}
        for name in names:
            if published.get(name) != digests[name]:
                msg = f"{name} on PyPI is not the file of the release"
                raise ListError(msg)


# ------------------------------------------------------------------------------- checking a draft
def unsigned(content: dict[str, Any]) -> dict[str, Any]:
    """Return the list as the workflow wrote it, without what the author fills in."""
    return {**content, "date": None, "corrects_results": None}


def read_draft_list(data: bytes) -> dict[str, Any]:
    """Read the list of a draft: the workflow's, or one left signed by an attempt that stopped."""
    try:
        return update_list.read_list(data, signed=False)
    except ListError:
        return unsigned(update_list.read_list(data))


def check_draft(version: str, folder: Path) -> tuple[dict[str, Any], dict[str, str]]:
    """Check everything about a draft but the signature; return its list and SHA-256 by name.

    The files are downloaded to ``folder``; those already there and right are kept.
    """
    tag = f"v{version}"
    commit = check_commit(tag)
    print(f"{tag} is commit {run('git', 'log', '-1', '--format=%h %cs %s', commit).strip()}")
    check_run(tag, commit)
    state = read_release(tag)
    if not state["isDraft"]:
        msg = f"{tag} is already published: {state['url']} (see the command verify)"
        raise ListError(msg)
    check_immutable_setting()
    remote = assets(state)
    expected = set(update_list.release_files(version))
    if LIST_NAME not in remote:
        msg = f"the draft lost {LIST_NAME}: put back the one of the run (artifact release-lists)"
        raise ListError(msg)
    names = set(remote) - {LIST_NAME, SIGNATURE_NAME}
    if names != expected:
        msg = (
            f"the draft lacks {sorted(expected - names)} and has {sorted(names - expected)}; if a "
            f"package is new in main, run this from the tag: git switch --detach {tag}"
        )
        raise ListError(msg)
    digests = {}
    for number, name in enumerate(sorted(expected), 1):
        print(f"[{number}/{len(expected)}] {name}", flush=True)
        path = folder / name
        if not (path.is_file() and update_list.file_sha256(path) == remote[name]):
            download(tag, name, folder)
        digests[name] = update_list.file_sha256(path)
        if digests[name] != remote[name]:
            msg = f"{name} was damaged on the way: run the command again"
            raise ListError(msg)
        check_attestation(path, tag, commit)
    content = read_draft_list(download(tag, LIST_NAME, folder).read_bytes())
    # The very bytes the workflow wrote, so that its attestation covers the installed sizes too.
    written = folder / f"unsigned-{LIST_NAME}"
    written.write_bytes(update_list.write_list(content))
    check_attestation(written, tag, commit)
    sizes = {
        entry["name"]: (
            (folder / entry["name"]).stat().st_size,
            digests[entry["name"]],
            entry["installed_size"],
        )
        for entry in content["files"]
        if entry["name"] in digests
    }
    if set(sizes) != {item.name for item in update_list.installers(version)} or (
        content != update_list.make_list(version, sizes)
    ):
        msg = "the list does not describe the files of the draft"
        raise ListError(msg)
    check_pypi(version, digests)
    print("The draft is complete, built by the workflow, and equal to PyPI.")
    return content, digests


# ------------------------------------------------------------------------------------ publishing
def upload_list(tag: str, folder: Path, data: bytes, signature: bytes) -> None:
    """Put the signed list and its signature in the draft and read them back."""
    for name, content in ((SIGNATURE_NAME, signature), (LIST_NAME, data)):
        (folder / name).write_bytes(content)
        run("gh", "release", "upload", tag, str(folder / name), "--repo", REPOSITORY, "--clobber")
        if download(tag, name, folder).read_bytes() != content:
            msg = f"GitHub returned another {name}"
            raise ListError(msg)


def numbers(version: str) -> tuple[int, ...]:
    """Return a final version as numbers, to compare."""
    return tuple(int(part) for part in version.split("."))


def latest_version() -> str:
    """Return the version GitHub offers as the latest: never one that is a pre-release."""
    tag = str(gh_json("api", f"repos/{REPOSITORY}/releases/latest")["tag_name"])
    return tag.removeprefix("v")


def publish(version: str, key_path: Path, corrects_results: bool, folder: Path) -> None:
    """Check the draft, sign the list, check the signature and publish the release."""
    tag = f"v{version}"
    keys = load_public_keys()
    key = load_private_key(key_path)
    name = key_name(key, keys)
    content, digests = check_draft(version, folder)
    today = datetime.datetime.now(tz=datetime.UTC).date().isoformat()
    content = {**content, "date": today, "corrects_results": corrects_results}
    data = update_list.write_list(content)
    update_list.read_list(data)
    signature = update_list.write_signature(key.sign(data))
    signed_by(data, signature, keys)
    candidate = release.is_candidate(version)
    latest = not candidate and numbers(version) > numbers(latest_version())
    print(data.decode())
    print(f"Signed with the {name} key. Corrects results: {'yes' if corrects_results else 'no'}.")
    if candidate:
        print("A candidate: a pre-release on GitHub, and no interface offers it.")
    elif latest:
        print("Shown as the latest version.")
    else:
        print("NOT the latest: a newer one is published.")
    print("Publishing cannot be undone: the files are closed, and Zenodo archives the version.")
    if input(f"To publish, type {version}: ").strip() != version:
        msg = "nothing was published"
        raise ListError(msg)
    upload_list(tag, folder, data, signature)
    # What was checked is what is published: GitHub's sums once more, right before it.
    state = read_release(tag)
    signed = {LIST_NAME: data, SIGNATURE_NAME: signature}
    for signed_name, signed_data in signed.items():
        path = folder / signed_name
        path.write_bytes(signed_data)
        digests[signed_name] = update_list.file_sha256(path)
    if not state["isDraft"] or assets(state) != digests:
        msg = "the draft changed while it was being checked: nothing was published"
        raise ListError(msg)
    shown = (
        f"--prerelease={'true' if candidate else 'false'}",
        f"--latest={'true' if latest else 'false'}",
    )
    run("gh", "release", "edit", tag, "--repo", REPOSITORY, "--draft=false", *shown)
    print(f"Published: https://github.com/{REPOSITORY}/releases/tag/{tag}")
    try:
        verify(version, latest=latest)
    except ListError as error:
        msg = f"{tag} IS published, but the check afterwards failed: {error}. Run verify {version}"
        raise ListError(msg) from error


def verify(version: str, *, latest: bool, wait: Callable[[float], None] = time.sleep) -> None:
    """Check a published release from outside, as the installed program will read it."""
    tag = f"v{version}"
    keys = load_public_keys()
    state = read_release(tag)
    if state["isDraft"]:
        msg = f"{tag} is still a draft"
        raise ListError(msg)
    candidate = release.is_candidate(version)
    if state["isPrerelease"] != candidate or (candidate and latest_version() == version):
        msg = f"GitHub shows {tag} as {'a final version' if candidate else 'a pre-release'}"
        raise ListError(msg)
    places = [f"download/{tag}"] + (["latest/download"] if latest else [])
    for place in places:
        address = f"https://github.com/{REPOSITORY}/releases/{place}"
        for attempt in range(1, 7):
            try:
                data = fetch(f"{address}/{LIST_NAME}")
                name = signed_by(data, fetch(f"{address}/{SIGNATURE_NAME}"), keys)
                content = update_list.read_list(data)
                if content["version"] != version:
                    msg = f"{place} still gives version {content['version']}"
                    raise ListError(msg)
                break
            except ListError:
                if attempt == 6:
                    raise
                wait(10)  # GitHub may take a moment to serve what was just published
        remote = assets(state)
        for entry in content["files"]:
            if remote.get(entry["name"]) != entry["sha256"]:
                msg = f"{entry['name']} is not the file of the signed list"
                raise ListError(msg)
        print(f"{place}: list of {version}, signed with the {name} key")
    if not state["isImmutable"]:
        msg = f"{tag} is published but not immutable"
        raise ListError(msg)
    print(f"{tag} is immutable and its files are those of the signed list.")


# ------------------------------------------------------------------------------------------- CLI
def main(argv: list[str] | None = None) -> int:
    """Run the command named in ``argv``."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    new_parser = commands.add_parser("new-key", help="make a private key with a password")
    new_parser.add_argument("name", choices=KEY_NAMES)
    new_parser.add_argument("--folder", type=Path, required=True, help="outside any repository")
    key_parser = commands.add_parser("check-key", help="open a private key and say which it is")
    key_parser.add_argument("key", type=Path)
    helps = {
        "check": "check a draft, without signing",
        "publish": "check a draft, sign its list and publish it",
        "verify": "check a published release",
    }
    for name, text in helps.items():
        command = commands.add_parser(name, help=text)
        command.add_argument("version", help="X.Y.Z or X.Y.ZrcN")
        if name != "verify":
            command.add_argument(
                "--folder", type=Path, help="where to download the files (about 3 GB)"
            )
        if name == "publish":
            command.add_argument("--key", type=Path, required=True, help="private key file")
            command.add_argument(
                "--corrects-results",
                choices=("yes", "no"),
                required=True,
                help="whether a version before this one gave wrong results that this one does "
                "not; yes also when one between them corrected it, for users skip versions",
            )
    args = parser.parse_args(argv)
    try:
        if args.command == "new-key":
            new_key(args.name, args.folder)
        elif args.command == "check-key":
            name = key_name(load_private_key(args.key), load_public_keys())
            print(f"It opens, and it is the {name} key.")
        else:
            version = args.version.removeprefix("v")
            if update_list.RE_VERSION.fullmatch(version) is None:
                msg = f"version {version!r} is not X.Y.Z or X.Y.ZrcN"
                raise ListError(msg)
            if args.command == "verify":
                verify(version, latest=version == latest_version())
                return 0
            folder = args.folder or Path(tempfile.gettempdir()) / f"omphys-release-{version}"
            folder.mkdir(parents=True, exist_ok=True)
            print(f"Files in {folder} (delete it when the release is out)")
            if args.command == "check":
                check_draft(version, folder)
            else:
                publish(version, args.key, args.corrects_results == "yes", folder)
    except (ListError, OSError) as error:
        print(f"STOPPED: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
