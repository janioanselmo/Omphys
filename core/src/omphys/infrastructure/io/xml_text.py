"""XML that comes from outside (a mesh or a CAD document), parsed without its entities."""

from __future__ import annotations

from typing import Any
from xml.etree import ElementTree
from xml.parsers import expat


class XmlError(ValueError):
    """The text is not XML, is damaged or declares entities."""


def parse_xml(data: bytes) -> ElementTree.Element:
    """Parse an XML file; one that declares entities is refused, and none is fetched.

    Raises
    ------
    XmlError
        If it declares entities, or cannot be read.
    """

    def refuse(*_: Any) -> None:
        msg = "it declares XML entities, which are not read"
        raise XmlError(msg)

    try:
        first = expat.ParserCreate()
        first.EntityDeclHandler = refuse
        first.Parse(data, True)
        return ElementTree.fromstring(data)  # it has no entities, as just checked
    except XmlError:
        raise
    except (expat.ExpatError, ElementTree.ParseError, LookupError, ValueError) as error:
        msg = f"it is not XML, or it is damaged: {error}"
        raise XmlError(msg) from error
