"""The YAML text of a model file, for the GUI, which edits it in place with ``ruamel.yaml``."""

from __future__ import annotations

from omphys.infrastructure.io.anchor_comments import Notes, cut_lines, follow, put, take, without

__all__ = ["Notes", "cut_lines", "follow", "put", "readable", "take", "without"]


def readable(text: str) -> bool:
    """Whether a text is YAML that can be read. Quick: it does not build the values."""
    import yaml

    try:
        yaml.compose(text, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
    except yaml.YAMLError:
        return False
    return True
