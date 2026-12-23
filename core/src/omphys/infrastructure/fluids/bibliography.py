"""Read the publications of a BibTeX file as :class:`~omphys.domain.materials.Reference`.

Only what CoolProp's own bibliography needs: one field per line and LaTeX accents.
"""

from __future__ import annotations

import re
import unicodedata

from omphys.domain.materials import Reference
from omphys.domain.shared import Identifier, InvariantViolationError

_FIELD = re.compile(r"""^\s*(\w+)\s*=\s*[{"](.*)[}"]\s*,?\s*$""")
_ACCENTS = {
    '"': "\u0308",
    "'": "\u0301",
    "`": "\u0300",
    "^": "\u0302",
    "~": "\u0303",
    "v": "\u030c",
    "c": "\u0327",
}
_ACCENT = re.compile(r"""\\(["'`^~]|[vc](?=[\s{]))\s*\{?\\?([A-Za-z])\}?""")
_SYMBOLS = (("{\\ss}", "ß"), ("\\ss", "ß"), ("\\&", "&"), ("$\\rho$", "rho"), ("--", "-"))


def _plain(text: str) -> str:
    """Text of a BibTeX value: accents as Unicode, no braces, single spaces."""
    for latex, plain in _SYMBOLS:
        text = text.replace(latex, plain)
    text = _ACCENT.sub(lambda m: m[2] + _ACCENTS[m[1]], text)
    text = re.sub(r"[{}$\\]", "", text)
    return unicodedata.normalize("NFC", " ".join(text.split()))


def _entry(bibliography: str, key: str) -> dict[str, str]:
    """Fields of an entry, by lower-case name; empty if there is no such entry."""
    start = bibliography.find("{" + key + ",")
    if start < 0:
        return {}
    body = bibliography[start:].split("\n@", 1)[0]
    found = (_FIELD.match(line) for line in body.splitlines())
    return {m[1].lower(): _plain(m[2]) for m in found if m}


def _cite(fields: dict[str, str], key: str) -> str:
    """Join the authors, title, place and year, whichever the entry has."""
    if not fields:
        return f"CoolProp bibliography key {key}"
    where = next(
        (fields[n] for n in ("journal", "booktitle", "publisher", "school") if n in fields), ""
    )
    if fields.get("volume"):
        number = f"({fields['number']})" if fields.get("number") else ""
        where = f"{where} {fields['volume']}{number}".strip()
    pages = fields.get("pages", "")
    title = f'"{fields["title"]}"' if fields.get("title") else ""
    parts = (fields.get("author", "").replace(" and ", ", "), title, where, pages)
    return ", ".join(p for p in (*parts, fields.get("year", "")) if p)


def reference(bibliography: str, keys: str, evaluated: str, url: str) -> Reference:
    """Build the reference of one or more entries.

    Parameters
    ----------
    bibliography : str
        Text of the BibTeX file.
    keys : str
        Keys of the entries, separated by commas; the first gives the DOI.
    evaluated : str
        How the values were obtained, added to the citation.
    url : str
        Link used when the first entry has no valid DOI.
    """
    names = [k.strip() for k in keys.split(",") if k.strip()]
    entries = [_entry(bibliography, name) for name in names]
    cited = []
    for index, (name, fields) in enumerate(zip(names, entries, strict=True)):
        doi = f", doi:{fields['doi']}" if index and fields.get("doi") else ""
        cited.append(_cite(fields, name) + doi)
    citation = f"{'; '.join(cited)}. {evaluated}"
    key = Identifier("_".join(names)[:64])
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", entries[0].get("doi", ""))
    if doi:
        try:
            return Reference(key, citation, doi=doi)
        except InvariantViolationError:
            pass  # malformed in the source: the link says where to look
    return Reference(key, citation, url=url)
