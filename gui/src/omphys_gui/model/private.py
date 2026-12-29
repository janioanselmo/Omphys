"""Take the folders of a computer out of a text: their names tell who the user and the client are.

It errs on the side of taking out too much. A folder may have spaces, so nothing tells where a path
without quotes ends: all up to the last separator that follows is taken for the path.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import fields, is_dataclass, replace
from typing import Any

GONE = "\u2026"
"""What stands where a folder was."""

_KINDS = (
    r"\.(?:bdf|bp|brep|csv|dat|fcstd|gif|h5|hdf5|html?|iges|igs|inp|json|log|md|mp4|msh|nas|nii|"
    r"npy|npz|obj|pdf|png|pvd|pvtu|py|step|stl|stp|tiff?|toml|txt|vtk|vtu|xdmf|xlsx?|xml|ya?ml)"
    r"(?!\w)"
)
"""Endings that tell a file from a folder (``Silva.Souza`` may be somebody)."""

_ROOT = re.compile(
    r"""(?<!\w)file:/*
    | (?<![A-Za-z])[A-Za-z]:[\\/]
    | (?<![\w:\\/])(?:\\{2,}|//)(?=[^\s\\/])
    | (?<![\w\\/])\\(?=[^\\/]+\\)
    | (?<![\w.])(?:~[A-Za-z_]*|\.{1,2}|%\w+%|\$\w+)[\\/]
    | (?<![\w.\\/])/(?:app|cluster|data|etc|export|gpfs|home|lustre|media|mnt|net|nfs|opt|
        private|projects?|root|scratch|srv|storage|tmp|users|usr|var|volumes|work|workspace)
        (?![\w.])
    """,
    re.VERBOSE | re.IGNORECASE,
)
_CLOSING = {
    "'": "'",
    '"': '"',
    "`": "`",
    "\u201c": "\u201d",
    "\u2018": "\u2019",
    "\u00ab": "\u00bb",
}
_FILE = re.compile(r"[^\s'\"`<>|\u201c\u201d\u2018\u2019\u00ab\u00bb]+" + _KINDS, re.IGNORECASE)
_RELATIVE = re.compile(rf".*[\\/](?=[^\\/]*{_KINDS})", re.IGNORECASE)
_ADDRESS = re.compile(r"https?://[^\s'\"<>]+")
_LEFT = re.compile(rf"\\|[\\/][^\\/]*{_KINDS}|[^\W\d_]{{3,}}/[^\W\d_]{{3,}}", re.IGNORECASE)


def base_name(path: str) -> str:
    """Return the name of the file that a path leads to; :data:`GONE` if it may be a folder.

    Examples
    --------
    >>> base_name("C:/Users/ana/My parts/left arm.step"), base_name("/home/ana")
    ('left arm.step', '\u2026')
    """
    name = re.split(r"[\\/]", path)[-1].strip()
    return name if re.search(_KINDS + "$", name, re.IGNORECASE) else GONE


def is_path(text: str) -> bool:
    """Whether a whole text is a path, by how it starts or by the kind of file it ends with."""
    found = _ROOT.match(text)
    file = re.fullmatch(rf"[^*+()]*[\\/][^\\/*+()]*{_KINDS}", text, re.IGNORECASE)
    return found is not None or file is not None


def without_library(material: str) -> str:
    """Return the name of a material of the library without the folders it is in.

    Examples
    --------
    >>> without_library("metals/copper"), without_library("C:/Users/ana")
    ('copper', '\u2026')
    """
    return base_name(material) if is_path(material) else material.rpartition("/")[2]


class Private:
    """Take the folders out of a text, and leave the names of the files.

    Parameters
    ----------
    folders : iterable of str or Path, optional
        Folders known to be the user's, in case one is written in a way that is not foreseen.

    Examples
    --------
    >>> private = Private()
    >>> private("read F:/My clients/Ana Souza/arm.step now")
    'read arm.step now'
    >>> private("cannot write in /home/ana"), private("50 W/m, rho*c/2")
    ('cannot write in \u2026', '50 W/m, rho*c/2')
    """

    def __init__(self, folders: Iterable[object] = ()) -> None:
        self._folders = sorted(
            {text for folder in folders if len(text := str(folder).rstrip("\\/")) > 3},
            key=len,
            reverse=True,
        )

    def __call__(self, text: str) -> str:
        """Return the text without folders."""
        addresses: list[str] = []

        def kept(found: re.Match[str]) -> str:
            addresses.append(found[0])
            return f"\0{len(addresses) - 1}\0"

        lines = _ADDRESS.sub(kept, text).split("\n")
        clean = "\n".join(self._line(line) for line in lines)
        return re.sub("\0(\\d+)\0", lambda found: addresses[int(found[1])], clean)

    def _line(self, text: str) -> str:
        done = ""
        while (found := _ROOT.search(text)) is not None:
            done += text[: found.start()]
            path = text[found.start() :]
            end = _closing(done[-1:], path)
            if end is None:  # to the last separator, and what follows the file
                tail = re.split(r"[\\/]", path)[-1]
                file = _FILE.search(tail)
                text = tail[file.start() :] if file is not None else GONE
                break
            done += base_name(path[:end])
            text = path[end:]
        text = _RELATIVE.sub("", done + text)
        for folder in self._folders:
            text = re.sub(re.escape(folder), GONE, text, flags=re.IGNORECASE)
        return text

    def doubtful(self, text: str) -> bool:
        """Whether a text that was cleaned still looks as if it named a folder."""
        return _LEFT.search(_ADDRESS.sub("", text)) is not None

    def everywhere(self, item: Any, but: frozenset[str] = frozenset()) -> Any:
        """Return a document with each of its texts cleaned, at any depth.

        Parameters
        ----------
        item : object
            A dataclass, a tuple, a text or anything else, which stays as it is.
        but : frozenset of str, optional
            Texts that stay: what the user typed to be read.
        """
        if isinstance(item, str):
            return item if item in but else self(item)
        if isinstance(item, tuple):
            return tuple(self.everywhere(one, but) for one in item)
        if is_dataclass(item) and not isinstance(item, type):
            changed = {f.name: self.everywhere(getattr(item, f.name), but) for f in fields(item)}
            return replace(item, **changed)
        return item


def _closing(quote: str, path: str) -> int | None:
    """Return where the quotes of a path close, if they do; the one of ``d'Avila`` does not."""
    if quote not in _CLOSING:
        return None
    found = re.search(re.escape(_CLOSING[quote]) + r"(?!\w)", path)
    return found.start() if found is not None else None
