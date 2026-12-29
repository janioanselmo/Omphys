"""The report of a run without a toolkit: the model in words, the views, the texts, the privacy."""

from __future__ import annotations

import json
import sys
from concurrent.futures import Future
from dataclasses import replace
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from omphys_gui.model import language, report
from omphys_gui.model.graphics import GraphicsCheck
from omphys_gui.model.library import LibraryMaterial
from omphys_gui.model.plots import Table, quantity_tables
from omphys_gui.model.private import Private
from omphys_gui.model.report import (
    MOST_FIELDS,
    ReportJob,
    checks,
    field_warnings,
    mesh_words,
    model_of_run,
    printed,
    ranges_table,
    shortened,
    solver_notes,
    views_to_show,
    write_report,
)
from omphys_gui.model.report_words import (
    ModelWords,
    as_written,
    expression_words,
    file_name,
    quantity_words,
)
from omphys_gui.model.results import open_results
from omphys_gui.model.schema import SchemaIndex
from omphys_gui.model.video import python_job
from omphys_runner.process import Cancellation

DATA = Path(__file__).parent / "data"
EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


@cache
def _index() -> SchemaIndex:
    from omphys.interfaces.api import model_schema

    return SchemaIndex(model_schema(modules=True))


def _words(data: dict[str, Any]) -> ModelWords:
    return ModelWords(data, _index())


def _manifest(run: str) -> dict[str, Any]:
    found: dict[str, Any] = json.loads((DATA / run / "manifest.json").read_text(encoding="utf-8"))
    return found


# ---------------------------------------------------------------------- words
@pytest.mark.parametrize(
    ("text", "told"),
    [
        ("25 degC", "25 °C"),
        ("9.810000000000001 m/s**2", "9.81 m/s²"),
        ("0.0033333333333333335 1/K", "0.00333333 1/K"),
        ("0.3", "0.3"),
        ("$h", None),
        ("wall", None),
        ("2 * T", None),
    ],
)
def test_values_as_they_are_printed(text: str, told: str | None) -> None:
    assert quantity_words(text) == told


def test_an_expression_keeps_its_names_and_its_operators() -> None:
    assert expression_words("if(t < 1.50[s], 2.0[m**2]*x1, y)") == "if(t < 1.5[s], 2[m²]*x1, y)"
    assert expression_words("T1**2") == "T1**2"


@pytest.mark.parametrize(
    "path", ["C:\\Users\\ana\\arm.step", "/home/ana/arm.step", "../ana/arm.step", "ana/arm.step"]
)
def test_a_file_is_told_without_its_folder(path: str) -> None:
    assert file_name(path) == "arm.step"


def test_a_file_name_does_not_take_a_fraction_for_a_folder() -> None:
    assert file_name("a/b") == "a/b" and file_name("x*(1/y.z)") == "x*(1/y.z)"


def test_the_conditions_are_told_with_the_titles_of_the_forms() -> None:
    words = _words(
        {
            "name": "steel_wall",
            "geometry": {"space": "3d", "source": {"primitive": "box"}},
            "physics": {
                "heat": {
                    "type": "heat_transfer",
                    "boundary_conditions": [
                        {
                            "type": "convection",
                            "boundaries": ["left", "right"],
                            "heat_transfer_coefficient": "50.0 W/(m^2*K)",
                            "external_temperature": "25 degC",
                        }
                    ],
                }
            },
            "studies": {
                "warm_up": {
                    "steps": [{"type": "transient", "span": {"end": "10 min", "step": "5 s"}}]
                }
            },
        }
    )
    assert (words.title, words.space, words.source) == ("Steel wall", "3D", "Box")
    (heat,) = words.physics()
    (condition,) = heat.conditions
    assert (heat.title, condition.title, condition.where) == (
        "Heat transfer",
        "Convection",
        "left, right",
    )
    assert condition.values == (
        "Heat transfer coefficient: 50 W/(m²·K); External temperature: 25 °C"
    )
    assert words.studies() == ("Transient (End: 10 min; Step: 5 s)",)


def test_two_physics_of_one_type_are_told_by_their_names() -> None:
    species = {"type": "species_transport"}
    words = _words({"physics": {"sugar": species, "salt": species}})
    assert [p.title.rpartition(" ")[2] for p in words.physics()] == ["(sugar)", "(salt)"]


def test_the_materials_and_their_sources() -> None:
    copper = LibraryMaterial(
        "metals/copper",
        "Copper",
        "",
        (("density", "8960 kg/m^3", "book"), ("thermal_conductivity", "400 W/(m*K)", "book")),
        (("book", "A book of metals"),),
    )
    words = _words(
        {
            "materials": {
                "wire": {
                    "regions": "core",
                    "library": "metals/copper",
                    "properties": {"density": "8900 kg/m^3"},
                },
                "skin": {
                    "regions": ["out"],
                    "properties": {
                        "density": {"value": "1 g/cm^3", "reference": "own"},
                        "thermal_conductivity": {
                            "table": {
                                "temperature": ["300 K", "400 K", "500 K"],
                                "value": ["1 W/(m*K)", "2 W/(m*K)", "3 W/(m*K)"],
                            }
                        },
                    },
                    "references": {"own": {"citation": "Our  test,\n 2026"}},
                },
            }
        }
    )
    (wire, skin), sources = words.materials({copper.id: copper})
    assert wire.title == "Copper" and wire.regions == "core"
    assert [p[1:] for p in wire.properties] == [("8900 kg/m³", ""), ("400 W/(m·K)", "[1]")]
    assert skin.properties[0][1:] == ("1 g/cm³", "[2]")
    assert skin.properties[1][1] == (
        "table of 3 points: 1 W/(m·K) at temperature = 300 K, to 3 W/(m·K) at 500 K"
    )
    assert sources == ("[1] A book of metals", "[2] Our test, 2026")


def test_a_library_file_that_changed_does_not_lend_its_new_values() -> None:
    copper = LibraryMaterial("metals/copper", "Copper", "", (("density", "1 kg/m^3", "a"),), ())
    words = _words({"materials": {"wire": {"library": "metals/copper"}}})
    ((wire,), _) = words.materials({copper.id: copper}, ["metals/copper"])
    assert wire.properties == () and "not repeated" in wire.note


def test_the_parameters_are_told_in_the_units_of_the_file() -> None:
    run = {
        "parameters": {"T": "298.15 K", "h": "30.0 W/(m^2*K)"},
        "physics": {"a": "298.15 K", "b": "30.0 W/(m^2*K)", "c": "(298.15[K]) + x"},
    }
    source = {
        "parameters": {"T": "25 degC", "h": "25 W/(m^2*K)"},
        "physics": {"a": "$T", "b": "$h", "c": "$T + x"},
    }
    told = as_written(run, source)
    assert told["physics"] == {"a": "25 degC", "b": "30.0 W/(m^2*K)", "c": "T + x"}
    assert told["parameters"] == {"T": "25 degC", "h": "30.0 W/(m^2*K)"}  # h was changed


# ---------------------------------------------------------------------- which model, which views
HEAT_SINK = (EXAMPLES / "thermal" / "heat_sink" / "model.yaml").read_text(encoding="utf-8")


def _of(text: str, folder: Path, *, keep: bool = True) -> dict[str, Any]:
    """Return the manifest that a run of a model writes, as far as the report asks."""
    from omphys.application.use_cases.run_model import (
        model_content,
        model_fingerprint,
        source_fingerprint,
    )
    from omphys.interfaces.api import validate_text

    found = validate_text(text, folder)
    model = {
        "name": found.data["name"],
        "sha256": model_fingerprint(found.data),
        "source_sha256": source_fingerprint(found.source),
    }
    return {"model": model | ({"content": model_content(found.data)} if keep else {})}


def test_the_model_of_the_run_is_told_apart_from_the_one_open(tmp_path: Path) -> None:
    manifest = _of(HEAT_SINK, tmp_path)
    same = model_of_run(manifest, HEAT_SINK + "\n# a comment\n", tmp_path)
    assert not same.changed and not same.other
    assert same.told is not None and same.told["parameters"]["T_air"] == "25 degC"
    wrong = HEAT_SINK + "\nviews:\n  A: {type: picture, cut: 3}\n"  # a view changes nothing
    assert model_of_run(manifest, wrong, tmp_path) == same
    changed = model_of_run(manifest, HEAT_SINK.replace("20 W ", "30 W "), tmp_path)
    assert changed.changed and changed.data == manifest["model"]["content"]
    assert changed.told is not None and changed.told["parameters"]["power"] == "20.0 W"
    other = model_of_run(manifest, HEAT_SINK.replace("name: heat_sink", "name: mine"), tmp_path)
    assert other.other and not other.changed and other.data is not None


def test_old_results_have_the_model_only_while_it_is_the_same(tmp_path: Path) -> None:
    manifest = _of(HEAT_SINK, tmp_path, keep=False)
    assert model_of_run(manifest, HEAT_SINK, tmp_path).data is not None
    assert model_of_run(manifest, HEAT_SINK.replace("20 W ", "30 W "), tmp_path).data is None
    manifest["model"]["sha256"] = "with other values of the parameters"
    found = model_of_run(manifest, HEAT_SINK, tmp_path)
    assert found.data is None and not found.changed


def test_the_views_of_the_report_are_the_saved_ones_in_their_order() -> None:
    results = open_results(DATA / "cantilever")
    text = "views:\n  B: {type: table, table: probes}\n  A: {type: picture, field: gone}\n  C: 3\n"
    shown = views_to_show(text, results, {"type": "picture", "field": "displacement"})
    assert [(one.name, one.automatic) for one in shown] == [
        ("B", False),
        ("A", False),
        ("C", False),
    ]


def test_without_saved_views_the_screen_comes_first_then_each_field() -> None:
    results = open_results(DATA / "cantilever")
    screen = {"type": "picture", "field": "von_mises_stress", "physics": "solid", "arrows": True}
    shown = views_to_show("name: x\n", results, screen)
    assert [one.view["field"] for one in shown] == ["von_mises_stress", "displacement"]
    assert shown[0].view == screen and [one.automatic for one in shown] == [False, True]
    assert len(views_to_show("", results, None)) == 2


def test_no_more_than_a_few_fields_are_chosen() -> None:
    results = open_results(DATA / "cantilever")
    many = replace(
        results, fields=tuple(replace(results.fields[0], name=f"f{n}") for n in range(20))
    )
    assert len(views_to_show("", many, None)) == MOST_FIELDS


# ---------------------------------------------------------------------- texts
def test_no_folder_of_the_user_is_told() -> None:
    private = Private([r"F:\My Clients\Ana & Co\part", "/home/ana/models"])
    assert private(r"cannot read F:\My Clients\Ana & Co\part\mesh.msh: gone") == (
        "cannot read mesh.msh: gone"
    )
    assert private("in /mnt/f/My Clients/Ana & Co/part/a.csv, line 3") == "in a.csv, line 3"
    assert private("C:/Users/ana/x.vtu is missing") == "x.vtu is missing"
    assert private("/home/bob/other/y.vtu") == "y.vtu"
    assert private("rho c_p |u| h / 2k, W/m, 1/2") == "rho c_p |u| h / 2k, W/m, 1/2"


@pytest.mark.parametrize(
    ("text", "told"),
    [
        ("read F:/Meus Clientes/Cliente Secreto/peca.step now", "read peca.step now"),
        (r"read 'F:\Meus Clientes\Cliente Secreto\a b.step' now", "read 'a b.step' now"),
        (
            r'cannot read "C:\\Users\\Ana Conceição\\peça.msh": gone',
            'cannot read "peça.msh": gone',
        ),
        ("read /mnt/f/Meus Clientes/Cliente Secreto/peca.step now", "read peca.step now"),
        (r"read \\servidor\Cliente Secreto\peca.step, line 3", "read peca.step, line 3"),
        ("read //servidor/Cliente Secreto/peca.step", "read peca.step"),
        ("cannot write in /home/fulano", "cannot write in …"),
        ("cannot write in C:/Users/Fulano", "cannot write in …"),
        ("cannot write in 'C:/Users/Fulano da Silva': full", "cannot write in '…': full"),
        ("cannot write in C:/Users/Fulano da Silva: full", "cannot write in …"),
        ("cannot write in C:/Users/Fulano da Silva/", "cannot write in …"),
        ("in C:/Users/fulano.silva", "in …"),
        ("in '/home/fulano.silva' and \"/home/ana\"", "in '…' and \"…\""),
        ("read 'C:/Users/D'Avila/Secreto/x.csv' now", "read 'x.csv' now"),
        ("from F:/Meus Clientes/Um/a.step to /home/fulano/b.msh", "from b.msh"),
        ("read ~/Cliente Secreto/x.csv", "read x.csv"),
        (r"read %USERPROFILE%\Cliente Secreto\x.csv", "read x.csv"),
        ("read ../Cliente Secreto/x.csv", "read x.csv"),
        ("read Cliente Secreto/x.csv", "x.csv"),
        ("file:///C:/Cliente Secreto/x.csv", "x.csv"),
        ("mesh=F:/Cliente Secreto (1)/x.msh)", "mesh=x.msh)"),
        ("one\nF:/Cliente Secreto/x.msh\nthree", "one\nx.msh\nthree"),
        ("rho c_p |u| h / 2k, W/m, 1/2", "rho c_p |u| h / 2k, W/m, 1/2"),
        ("rho*g*beta*(T - T0)/(2.5*mu), 5 kg/m/s", "rho*g*beta*(T - T0)/(2.5*mu), 5 kg/m/s"),
        ("https://site.org/home/a/table.html, p. 2", "https://site.org/home/a/table.html, p. 2"),
    ],
)
def test_a_path_leaves_no_folder_even_with_spaces(text: str, told: str) -> None:
    for private in (Private(), Private(["F:/Meus Clientes/C", "C:/Users/Fulano"])):
        assert private(text) == told
        assert not private.doubtful(told)


def test_a_folder_beside_a_known_one_is_not_cut_in_the_middle() -> None:
    private = Private(["F:/Meus Programas/M"])
    assert private("read F:/Meus Programas/Marcia Silva/x.step") == "read x.step"
    assert private("read F:/Meus Programas/M Silva/x.step") == "read x.step"


def test_a_note_that_may_still_name_a_folder_is_left_out_and_counted() -> None:
    notes = ["fine, 2 W/m", r"see Cliente\partes", "see Clientes/Ana Souza/partes", "F:/A b/x.msh"]
    told = solver_notes({"engine": {"notes": notes}}, Private())
    assert told == (
        "fine, 2 W/m",
        "x.msh",
        "Notes left out, because they seem to name folders of a computer: 2.",
    )
    manifest = {"engine": {"adaptive": {"warning": r"see Cliente\partes"}}}
    assert checks(manifest, Private())[1] == ["The mesh was not refined as far as it was asked."]


def test_a_table_is_printed_in_words_without_idle_columns() -> None:
    results = open_results(DATA / "cantilever")
    table = next(t for t in quantity_tables(results.manifest) if t.key == "probes")
    told = printed(table, results, _index().type_title)
    assert told.header[0] == "Field" and "Study" not in told.header
    assert told.rows[0][0].startswith("Displacement")
    round_off = Table("", ("minimum", "maximum"), ((-1e-15, 100.0), (1e-9, 1.0)))
    assert printed(round_off, results, _index().type_title).rows == (("0", "100"), ("1e-09", "1"))


def test_the_range_of_a_vector_says_that_it_is_of_its_components() -> None:
    table = ranges_table(open_results(DATA / "cantilever"), _index().type_title)
    assert table is not None
    assert [row[0] for row in table.rows] == ["Displacement, components", "Von mises stress"]


def test_a_long_table_keeps_both_ends_and_says_what_was_left_out() -> None:
    rows, note = shortened(range(1000), 40)
    assert (rows[0], rows[-1], len(rows)) == (0, 999, 40) and "40 of the 1000" in note
    assert shortened([1, 2], 40) == ((1, 2), "")


WARNING = {
    "study": "s",
    "step": 1,
    "physics": "heat",
    "material": "steel",
    "property": "thermal_conductivity",
    "regions": ["wall"],
    "field": "temperature",
    "unit": "K",
    "kind": "extrapolated",
    "range_of_table": [300.0, 500.0],
    "range_of_field": [290.0, 812.5],
}


def test_a_field_out_of_the_range_of_the_data_is_told_beside_it_and_in_the_checks() -> None:
    results = open_results(DATA / "heated_plate")
    field = replace(results.fields[0], study="s", step=1, physics="heat")
    (text,) = field_warnings({"warnings": [WARNING]}, field)
    assert text == (
        "Temperature goes from 290 to 812.5 K in wall, outside the range where thermal "
        "conductivity of steel is known (300 to 500 K). Beyond it the last value of the table "
        "was used."
    )
    assert field_warnings({"warnings": [WARNING]}, replace(field, name="pressure")) == ()
    good, bad = checks({"warnings": [WARNING]}, Private([]))
    assert bad == [text] and not any("warned of no field" in line for line in good)


def test_a_property_known_at_one_value_only_is_told_so_in_the_language_of_the_window() -> None:
    entry = {**WARNING, "kind": "valid_for", "property": "youngs_modulus"}
    entry["range_of_table"] = [310.15, 310.15]
    (text,) = field_warnings({"warnings": [entry]}, None)
    assert text.endswith("but Young's modulus of steel is known only at 310.15 K.")
    language.use("pt_BR")
    try:
        (text,) = field_warnings({"warnings": [{**entry, "property": "density"}]}, None)
    finally:
        language.use("en")
    assert text.endswith("mas a propriedade densidade de steel só é conhecida em 310.15 K.")


def test_the_checks_say_what_is_poor() -> None:
    manifest = _manifest("heated_plate")
    good, bad = checks(manifest, Private([]))
    assert not bad and any("quality of 0.9 " in line for line in good)
    manifest["mesh"]["quality"]["below_threshold"] = 3
    _, bad = checks(manifest, Private([]))
    assert len(bad) == 1 and "3 of the 308 cells" in bad[0]
    assert mesh_words(manifest).startswith("308 cells and 185 vertices.")
    level = _words({"mesh": {"level": "very_fine"}}).mesh_level
    assert mesh_words(manifest, level).endswith(" Level: Very fine.")
    assert _words({"mesh": {"max_size": "1 mm"}}).mesh_level == ""


# ---------------------------------------------------------------------- the process
def _job(target: Path) -> ReportJob:
    return ReportJob(str(DATA / "heated_plate"), str(target), "", str(target.parent))


def test_the_job_goes_and_comes_back_as_json() -> None:
    job = replace(_job(Path("a.html")), shown={"type": "table"}, no_pictures="none")
    assert ReportJob.from_json(job.to_json()) == job


def test_a_report_that_fails_leaves_the_one_that_was_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "r.html"
    target.write_text("the old one", encoding="utf-8")
    code = 'print(\'{"problem": "no luck"}\'); raise SystemExit(1)'
    monkeypatch.setattr(report, "python_job", lambda *_: [sys.executable, "-c", code])
    outcome = write_report(_job(target))
    assert not outcome.ok and outcome.problem == "no luck"
    assert target.read_text(encoding="utf-8") == "the old one"
    assert list(tmp_path.iterdir()) == [target]


DIES = "print('vtkOSOpenGLRenderWindow: WARN| osmesa.dll not found', flush=True); os._exit(3)"
"""What VTK leaves on a machine without OpenGL, when it is asked to draw all the same."""


def _dying(monkeypatch: pytest.MonkeyPatch, *, always: bool) -> None:
    """Have the job die where it draws, or always; without pictures it writes a file."""
    code = (
        "import json, os, sys; job = json.load(open(sys.argv[1], encoding='utf-8'))\n"
        f"if {always} or not job['no_pictures']: {DIES}\n"
        "open(sys.argv[2], 'w', encoding='utf-8').write(job['no_pictures'])\n"
        'print(\'{"notes": ["one"]}\')'
    )
    monkeypatch.setattr(
        report, "python_job", lambda _, job, out: [sys.executable, "-c", code, str(job), str(out)]
    )


def _checked(monkeypatch: pytest.MonkeyPatch, *, ok: bool) -> None:
    answer: Future[GraphicsCheck] = Future()
    answer.set_result(GraphicsCheck(ok=ok, reason="" if ok else "no OpenGL"))
    monkeypatch.setattr(report, "start_graphics_check", lambda: answer)


@pytest.mark.parametrize("ok", [True, False], ids=["the check was wrong", "it cannot draw"])
def test_a_machine_that_cannot_draw_gets_the_report_without_pictures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ok: bool
) -> None:
    _dying(monkeypatch, always=False)
    _checked(monkeypatch, ok=ok)
    outcome = write_report(_job(tmp_path / "r.html"))
    assert outcome.ok, outcome.problem
    assert "could not draw" in outcome.notes[0] and outcome.notes[1:] == ("one",)
    assert "cannot draw pictures" in outcome.target.read_text(encoding="utf-8")


def test_the_noise_of_a_library_is_never_the_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _dying(monkeypatch, always=True)
    _checked(monkeypatch, ok=True)
    outcome = write_report(_job(tmp_path / "r.html"))
    assert outcome.problem == "the program that writes the report stopped before the end"


def test_a_report_cancelled_while_the_check_goes_on_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(report, "start_graphics_check", Future)  # it never answers
    cancellation = Cancellation()
    cancellation.cancel()
    _dying(monkeypatch, always=False)
    outcome = write_report(_job(tmp_path / "r.html"), cancellation=cancellation)
    assert outcome.cancelled and not list(tmp_path.iterdir())


def test_a_folder_that_is_not_there_is_a_problem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    code = "import sys; open(sys.argv[1], 'w').write('x'); print('{\"notes\": []}')"
    monkeypatch.setattr(
        report, "python_job", lambda _module, _job, out: [sys.executable, "-c", code, str(out)]
    )
    outcome = write_report(_job(tmp_path / "gone" / "r.html"))
    assert not outcome.ok and "r.html" in outcome.problem
    assert write_report(_job(tmp_path / "r.html")).ok


def test_the_process_speaks_the_language_of_the_window(tmp_path: Path) -> None:
    language.use("pt_BR")
    try:
        assert python_job("m", tmp_path, tmp_path)[-1] == "pt_BR"
        assert report.proposed_name(open_results(DATA / "cantilever")).endswith("_relatorio.html")
    finally:
        language.use("en")
