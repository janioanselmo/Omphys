"""The FreeCAD add-on's copy of the engine runner is identical to ``omphys-runner``."""

import importlib.util
import sys
from pathlib import Path

_PATH = Path(__file__).resolve().parent.parent / "vendor_runner.py"
_SPEC = importlib.util.spec_from_file_location("omphys_vendor_runner_tool", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
vendor_runner = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = vendor_runner
_SPEC.loader.exec_module(vendor_runner)


def test_the_add_on_copy_of_the_runner_is_identical() -> None:
    assert vendor_runner.differences() == [], "run: uv run python scripts/vendor_runner.py"


def test_vendor_writes_a_copy_and_check_sees_changes(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "a.py").write_text("A = 1\n", encoding="utf-8")
    target = tmp_path / "target"
    assert vendor_runner.differences(source, target) == ["a.py: missing in the copy"]
    assert [p.name for p in vendor_runner.vendor(source, target)] == ["a.py"]
    assert vendor_runner.differences(source, target) == []
    (target / "a.py").write_text("A = 2\n", encoding="utf-8")
    (target / "old.py").write_text("", encoding="utf-8")
    assert vendor_runner.differences(source, target) == [
        "old.py: not in the runner",
        "a.py: differs from the runner",
    ]
    vendor_runner.vendor(source, target)
    assert vendor_runner.differences(source, target) == []
    assert not (target / "old.py").exists()
