"""The study file of a sensitivity study, its checks and its indices (no Qt)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from omphys_gui.model import uq
from omphys_gui.model.document import DocumentError, ModelDocument
from omphys_gui.model.results import ResultsError
from omphys_gui.model.uq import Uncertain
from omphys_gui.model.validation import validate

DATA = Path(__file__).resolve().parent / "data"


@pytest.fixture
def model(examples: Path, tmp_path: Path) -> ModelDocument:
    shutil.copyfile(examples / "thermal" / "wall_sweep" / "model.yaml", tmp_path / "model.yaml")
    return ModelDocument.open(tmp_path / "model.yaml")


def messages(study: ModelDocument, model: ModelDocument) -> list[str]:
    return [f.message for f in uq.check_study(study, model)]


def probed(study: ModelDocument, model: ModelDocument) -> list[tuple[str, str]]:
    result = validate(uq.probe_text(study, model), model.base_folder)
    return [(".".join(map(str, f.path)), f.message) for f in uq.probe_findings(study, result)]


def test_a_new_study_is_written_beside_the_model(model: ModelDocument) -> None:
    study = uq.create_study(model)
    assert study.path == model.base_folder / "uq.yaml" and study.path.is_file()
    assert uq.create_study(model).path == model.base_folder / "uq2.yaml"
    assert messages(study, model) == ["add at least two uncertain parameters"]
    assert uq.runs_of(study) == 0
    uq.add_input(study, model, "k")
    uq.add_input(study, model, "T_air")
    assert (
        "parameters:\n"
        "  k: {type: uniform, min: 13.41 W/(m*K), max: 16.39 W/(m*K)}\n"
        "  T_air: {type: uniform, min: 18 degC, max: 22 degC}\n"
        'results: []                # patterns such as "probe.*"'
    ) in study.text
    assert "seed: 1                    # the same seed" in study.text
    assert messages(study, model) == [] and probed(study, model) == []
    assert uq.runs_of(study) == 10 * 3
    with pytest.raises(DocumentError, match="save the model first"):
        uq.create_study(ModelDocument())


def test_the_file_the_form_writes_is_one_the_engine_takes(model: ModelDocument) -> None:
    """The rules here are copies of the engine's: compare them on the same files."""
    from omphys.application.dto.uq import read_study_file, to_study
    from omphys.domain.shared import Quantity

    declared = {n: Quantity.parse(str(v)) for n, v in model.value(("parameters",)).items()}
    study = uq.create_study(model)
    for name in ("k", "h", "L"):
        uq.add_input(study, model, name)

    def engine_says() -> tuple[bool, int]:
        plain = json.loads(json.dumps(study.data))
        file, _ = read_study_file(plain, model.base_folder)
        found = None if file is None else to_study(file.document, declared)[0]
        return found is not None, 0 if found is None else found.size

    def same() -> bool:
        ok = not messages(study, model) and not probed(study, model)
        return engine_says() == (ok, uq.runs_of(study) if ok else 0)

    assert same()
    uq.set_method(study, "sobol")
    assert study.value(("samples",)) == 16 and same()
    uq.set_option(study, "second_order", True)
    assert uq.runs_of(study) == 16 * 8 and same()
    uq.set_option(study, "samples", 12)
    assert "power of 2" in messages(study, model)[0] and same()
    uq.set_option(study, "samples", 4096)
    assert "more than the engine takes" in messages(study, model)[0] and same()
    uq.set_option(study, "samples", 64)
    uq.set_kind(study, uq.read_inputs(study)[0], "normal")
    uq.set_end(study, uq.read_inputs(study)[0], "min", "")
    assert same()
    uq.set_method(study, "morris")
    assert "second_order" not in study.text
    assert messages(study, model) == ["min is missing; morris samples the ends of every range"]
    assert same()
    uq.set_kind(study, uq.read_inputs(study)[0], "log_uniform")
    assert same()
    for key, text in (("min", "-1 W/(m*K)"), ("min", "900 W/(m*K)"), ("min", "3 K")):
        uq.set_end(study, uq.read_inputs(study)[0], key, text)
        assert probed(study, model) and same(), text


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
    assert messages(study, model) == [] and probed(study, model) == []
    uq.set_kind(study, uq.read_inputs(study)[1], "uniform")
    assert uq.read_inputs(study)[1].values == {"min": "190 degC", "max": "210 degC"}
    uq.set_kind(study, uq.read_inputs(study)[1], "normal")
    assert uq.read_inputs(study)[1].values == {
        "mean": "200 degC", "std": "5 K", "min": "190 degC", "max": "210 degC",
    }  # fmt: skip
    uq.set_kind(study, uq.read_inputs(study)[0], "uniform")  # $k has no unit to compute with
    assert uq.read_inputs(study)[0].values == {"min": "$(0.9*k)", "max": "$(1.1*k)"}
    assert probed(study, model) == []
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
    study.set_value(("samples",), "many")
    found = {".".join(map(str, f.path)): f.message for f in uq.check_study(study, model)}
    assert "whole number" in found["samples"]
    assert "does not fit the mean" in found["parameters.k.std"]
    assert "does not declare" in found["parameters.q"]
    assert "uniform, log_uniform, normal" in found["parameters.h.type"]
    study.set_text("method: [")
    assert uq.check_study(study, model)[0].line is not None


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
