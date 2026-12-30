"""The study file of a sensitivity study, its checks and its indices (no Qt)."""

from __future__ import annotations

import json
import math
import shutil
import sys
from pathlib import Path

import pytest

from omphys_gui.model import uq
from omphys_gui.model.document import DocumentError, ModelDocument
from omphys_gui.model.results import ResultsError
from omphys_gui.model.shown_units import ShownUnits
from omphys_gui.model.uq import Uncertain

DATA = Path(__file__).resolve().parent / "data"


@pytest.fixture
def model(examples: Path, tmp_path: Path) -> ModelDocument:
    shutil.copyfile(examples / "thermal" / "wall_sweep" / "model.yaml", tmp_path / "model.yaml")
    return ModelDocument.open(tmp_path / "model.yaml")


def check(study: ModelDocument, model: ModelDocument) -> uq.StudyState:
    return uq.check_study(study.text, model.text, model.base_folder)


def messages(study: ModelDocument, model: ModelDocument) -> list[str]:
    return [f.message for f in check(study, model).findings]


def test_a_new_study_is_written_beside_the_model(model: ModelDocument) -> None:
    study = uq.create_study(model)
    assert study.path == model.base_folder / "uq.yaml" and study.path.is_file()
    assert uq.create_study(model).path == model.base_folder / "uq2.yaml"
    assert "at least two uncertain parameters" in messages(study, model)[0]
    assert check(study, model).runs == 0
    uq.add_input(study, model, "k")
    uq.add_input(study, model, "T_air")
    assert (
        "parameters:\n"
        "  k: {type: uniform, min: 13.41 W/(m*K), max: 16.39 W/(m*K)}\n"
        "  T_air: {type: uniform, min: 18 degC, max: 22 degC}\n"
        'results: []                # patterns such as "probe.*"'
    ) in study.text
    assert "seed: 1                    # the same seed" in study.text
    assert messages(study, model) == []
    assert check(study, model).runs == 10 * 3
    with pytest.raises(DocumentError, match="save the model first"):
        uq.create_study(ModelDocument())


def test_what_the_form_writes_is_checked_by_the_engines_rules(model: ModelDocument) -> None:
    study = uq.create_study(model)
    for name in ("k", "h", "L"):
        uq.add_input(study, model, name)
    assert check(study, model) == uq.StudyState((), 10 * 4, 10)
    uq.set_method(study, "sobol")
    assert study.value(("samples",)) == 16 and check(study, model).runs == 16 * 5
    uq.set_option(study, "second_order", True)
    assert check(study, model).runs == 16 * 8
    uq.set_option(study, "samples", 12)
    assert "power of 2" in messages(study, model)[0] and check(study, model).runs == 0
    uq.set_option(study, "samples", 4096)
    assert "more than 10000" in messages(study, model)[0]
    uq.set_option(study, "samples", 64)
    uq.set_kind(study, uq.read_inputs(study)[0], "normal")
    uq.set_end(study, uq.read_inputs(study)[0], "min", "")
    assert messages(study, model) == []
    uq.set_method(study, "morris")
    assert "second_order" not in study.text
    assert "give min and max to the normal distribution of k" in messages(study, model)[0]
    uq.set_kind(study, uq.read_inputs(study)[0], "log_uniform")
    assert messages(study, model) == []
    for text, said in (
        ("-1 W/(m*K)", "positive min"),
        ("900 W/(m*K)", "min must be below max"),
        ("3 K", "do not have the same dimension"),
    ):
        uq.set_end(study, uq.read_inputs(study)[0], "min", text)
        (finding,) = check(study, model).findings
        assert said in finding.message and finding.path == ("parameters", "k"), text


def test_a_wrong_model_is_told_from_a_wrong_study(model: ModelDocument) -> None:
    study = uq.create_study(model)
    broken = uq.check_study(study.text, "parameters: [", model.base_folder).findings
    assert broken and broken[0].message.startswith("the model: ") and broken[0].line is None


def test_a_check_that_cannot_be_made_says_why(
    model: ModelDocument, monkeypatch: pytest.MonkeyPatch
) -> None:
    study = uq.create_study(model)
    monkeypatch.setitem(sys.modules, "omphys.interfaces.uq", None)
    assert "the check failed: " in messages(study, model)[0]


def test_edits_keep_the_comments(model: ModelDocument, tmp_path: Path) -> None:
    path = tmp_path / "uq.yaml"
    path.write_text(
        "uq_version: 1\nmodel: model.yaml\nmethod: sobol   # variance\nsamples: 8\n"
        "resamples: 200   # enough here\nparameters:\n"
        "  # from the supplier\n"
        "  k: {type: normal, mean: $k, std: $(0.1*k)}   # datasheet\n"
        "  T_hot: {type: normal, mean: 200 degC, std: 5 K}\n",
        encoding="utf-8",
    )
    study = uq.open_study(path, model.path)
    assert uq.read_inputs(study)[0] == Uncertain("k", "normal", {"mean": "$k", "std": "$(0.1*k)"})
    assert messages(study, model) == []
    uq.set_kind(study, uq.read_inputs(study)[1], "uniform")
    assert uq.read_inputs(study)[1].values == {"min": "190 degC", "max": "210 degC"}
    uq.set_kind(study, uq.read_inputs(study)[1], "normal")
    assert uq.read_inputs(study)[1].values == {
        "mean": "200 degC", "std": "5 K", "min": "190 degC", "max": "210 degC",
    }  # fmt: skip
    uq.set_kind(study, uq.read_inputs(study)[0], "uniform")  # $k has no unit to compute with
    assert uq.read_inputs(study)[0].values == {"min": "$(0.9*k)", "max": "$(1.1*k)"}
    assert messages(study, model) == []
    uq.set_patterns(study, ["probe.*"])
    for comment in ("# variance", "# enough here", "# from the supplier", "# datasheet"):
        assert comment in study.text
    uq.remove_input(study, "k")
    uq.remove_input(study, "T_hot")
    assert uq.read_inputs(study) == ()
    uq.add_input(study, model, "h")
    assert "  h: {type: uniform" in study.text


def test_wrong_distributions_say_where(model: ModelDocument) -> None:
    study = uq.create_study(model)
    study.set_value(
        ("parameters",),
        {
            "k": {"type": "normal", "mean": "15 W/(m*K)", "std": "1 K"},
            "q": {"type": "uniform", "min": 1, "max": 2},
            "h": {"type": "triangle"},
        },
    )
    found = {".".join(map(str, f.path)): f for f in check(study, model).findings}
    assert "triangle" in found["parameters.h"].message
    study.remove(("parameters", "h"))
    found = {".".join(map(str, f.path)): f for f in check(study, model).findings}
    assert "same dimension" in found["parameters.k"].message
    assert "no such parameter" in found["parameters.q"].message
    assert found["parameters.q"].line == study.line_of(("parameters", "q"))
    study.set_value(("samples",), "many")
    assert check(study, model).findings[0].path == ("samples",)
    study.set_text("method: [")
    assert check(study, model).findings[0].line is not None


def test_a_study_of_another_model_is_not_opened(model: ModelDocument, tmp_path: Path) -> None:
    study = uq.create_study(model)
    assert study.path is not None
    assert uq.open_study(study.path, model.path).text == study.text
    with pytest.raises(DocumentError, match="open that model first"):
        uq.open_study(study.path, tmp_path / "other.yaml")
    with pytest.raises(DocumentError, match="no uq_version"):
        uq.open_study(tmp_path / "model.yaml", model.path)


def test_the_indices_of_a_sobol_study() -> None:
    study = uq.open_indices(DATA / "wall_sobol")
    assert (study.method, study.samples, study.runs, study.study) == ("sobol", 8, 48, "uq.yaml")
    assert study.notes == ("results pattern 'domain.*' matched no result",)
    result = study.results[0]
    assert (result.name, result.unit) == ("probe.cooled.heat.temperature", "K")
    table = study.table(result)
    assert table.header == ("index", "parameter", "with", "value", "half_width")
    rows = (DATA / "wall_sobol" / "uq.csv").read_text(encoding="utf-8").splitlines()[1:6]
    assert [",".join(("" if c is None else str(c)) for c in row) for row in table.rows] == [
        ",".join(row.split(",")[2:7]) for row in rows
    ]
    bars = uq.bars_of(study, result)
    assert bars.parameters == ("h", "k") and bars.axis == "share of the variance"
    assert [label for label, _, _ in bars.series] == ["S1, alone", "ST, with its interactions"]
    assert bars.series[1][1] == (0.46557471339577783, 0.12052890828808652)


def test_the_indices_of_a_morris_study() -> None:
    study = uq.open_indices(DATA / "wall_morris" / "uq.json")
    result = study.results[0]
    bars = uq.bars_of(study, result)
    assert bars.parameters == ("h", "k", "T_hot") and bars.axis == "effect (K)"
    (_, sizes, halves), (_, spreads, none) = bars.series
    assert sizes[0] == pytest.approx(46.247612) and halves[0] == pytest.approx(9.6900316)
    assert spreads[0] == pytest.approx(11.569806) and all(h != h for h in none)
    assert study.table(result).header[-2:] == ("value [K]", "half_width [K]")


def test_a_file_that_is_no_summary_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ResultsError, match="no study summary"):
        uq.open_indices(tmp_path)
    (tmp_path / "uq.json").write_text("{", encoding="utf-8")
    with pytest.raises(ResultsError, match="not valid JSON"):
        uq.open_indices(tmp_path)
    (tmp_path / "uq.json").write_text('{"study": {"method": "fast"}}', encoding="utf-8")
    with pytest.raises(ResultsError, match="does not hold"):
        uq.open_indices(tmp_path)


def test_an_index_without_a_number_does_not_hide_the_study(tmp_path: Path) -> None:
    data = json.loads((DATA / "wall_morris" / "uq.json").read_text(encoding="utf-8"))
    entry = next(iter(data["results"].values()))
    entry["indices"][0].update(value=None, half_width=None)
    (tmp_path / "uq.json").write_text(json.dumps(data), encoding="utf-8")
    index = uq.open_indices(tmp_path).results[0].indices[0]
    assert math.isnan(index.value) and index.half_width is None


def test_the_effects_on_a_temperature_are_differences() -> None:
    study = uq.open_indices(DATA / "wall_morris")
    result = study.results[0]
    what = study.measured(result)
    assert what is not None and what.difference
    units = ShownUnits()
    units.choose(what, "degF")
    scale = units.scale(what)
    table = study.table(result, scale)
    assert table.header[-2:] == ("value [degF]", "half_width [degF]")
    plain = study.table(result)
    for one, other in zip(table.rows, plain.rows, strict=True):
        assert one[-2] == pytest.approx(1.8 * other[-2])
    bars, si = uq.bars_of(study, result, scale), uq.bars_of(study, result)
    assert bars.series[0][1] == pytest.approx([1.8 * v for v in si.series[0][1]])
    assert "\N{DEGREE SIGN}F" in bars.axis
    shares = uq.open_indices(DATA / "wall_sobol")
    assert shares.measured(shares.results[0]) is None
