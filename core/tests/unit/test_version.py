from packaging.version import Version

import omphys


def test_version_is_pep440() -> None:
    assert Version(omphys.__version__)
