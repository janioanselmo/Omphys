"""The report for other front ends: whether a model is the one of a run, and its materials."""

from __future__ import annotations

import hashlib
from pathlib import Path

from omphys.application.use_cases.run_model import model_fingerprint, source_fingerprint
from omphys.interfaces.api import validate_text
from omphys.interfaces.report import (
    ReportDocument,
    Section,
    library_fingerprint,
    made_by,
    write_report,
)

ROOT = Path(__file__).resolve().parents[4]
MODEL = (ROOT / "examples" / "thermal" / "heat_sink" / "model.yaml").read_text(encoding="utf-8")


def _manifest(text: str, folder: Path) -> dict[str, object]:
    report = validate_text(text, folder)
    return {
        "model": {
            "sha256": model_fingerprint(report.data),
            "source_sha256": source_fingerprint(report.source),
        }
    }


def test_comments_and_views_do_not_make_another_model(tmp_path: Path) -> None:
    manifest = _manifest(MODEL, tmp_path)
    later = MODEL + "\n# more\nviews:\n  Hot: {type: picture, field: temperature}\n"
    assert made_by(manifest, validate_text(later, tmp_path), exactly=True)
    other = validate_text(MODEL.replace("20 W ", "30 W "), tmp_path)
    assert other.data != validate_text(MODEL, tmp_path).data
    assert not made_by(manifest, other)


def test_other_values_of_the_parameters_are_the_same_model_but_not_exactly(tmp_path: Path) -> None:
    manifest = _manifest(MODEL, tmp_path)
    manifest["model"]["sha256"] = "of the run with --set"  # type: ignore[index]
    model = validate_text(MODEL, tmp_path)
    assert made_by(manifest, model) and not made_by(manifest, model, exactly=True)
    assert not made_by({}, model)


def test_the_fingerprint_of_a_library_material_is_that_of_its_file(tmp_path: Path) -> None:
    file = ROOT / "data" / "materials" / "metals" / "copper.yaml"
    (tmp_path / "materials" / "metals").mkdir(parents=True)
    copy = tmp_path / "materials" / "metals" / "copper.yaml"
    copy.write_bytes(file.read_bytes())
    expected = hashlib.sha256(file.read_bytes()).hexdigest()
    assert library_fingerprint("metals/copper", tmp_path) == expected
    assert library_fingerprint("metals/nothing_like_it", tmp_path) is None
    assert library_fingerprint("not a name!", tmp_path) is None


def test_write_a_report_of_ones_own(tmp_path: Path) -> None:
    written = write_report(ReportDocument("Mine", (Section("One", ("a",)),)), tmp_path / "m.html")
    assert "<li>a</li>" in written.path.read_text(encoding="utf-8")
