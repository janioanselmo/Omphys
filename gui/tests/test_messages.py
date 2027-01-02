"""The messages of the check and of a run in the language of the interface (ADR 0073)."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from typing import Any

import pytest

from omphys_gui.model import language, messages
from omphys_gui.model.messages import Messages, in_language, log_line, of_run, read, translated
from omphys_gui.model.validation import Finding, Severity, validate


@pytest.fixture
def portuguese() -> Iterator[None]:
    language.use("pt_BR")
    yield
    language.use(language.ENGLISH)


@pytest.mark.usefixtures("portuguese")
@pytest.mark.parametrize(
    ("english", "expected"),
    [
        ("Field required", "campo obrigatório"),
        (
            "physics heat: region wall has no material (needs density, heat_capacity)",
            "física heat: a região wall não tem material (precisa de density, heat_capacity)",
        ),
        (
            "unknown parameter 'nope'; parameters: none",
            "o parâmetro 'nope' não existe; parâmetros: não há",
        ),
        (
            "Extra inputs are not permitted; did you mean min_size or max_size?",
            "esta chave não existe aqui; você quis dizer min_size ou max_size?",
        ),
        (
            "study main, step 1: solves flow, then heat",
            "estudo main, passo 1: resolve flow, depois heat",
        ),
        ("  heat reads T from flow (coupling a)", "  heat lê T de flow (acoplamento a)"),
        (
            "physics heat: advection reads velocity along r only: velocity_z not given, taken as "
            "zero; give velocity_z: {expression: velocity_z}, or 0 m/s if that is meant",
            "física heat: a advecção lê velocity só ao longo de r: falta velocity_z, que fica em "
            "zero; dê velocity_z: {expression: velocity_z}, ou 0 m/s se for essa a intenção",
        ),
        (
            "physics c: advection reads u along x only: velocity_y, velocity_z not given, taken "
            "as zero; give velocity_y: {expression: u_y}, velocity_z: {expression: u_z}, or 0 m/s "
            "if that is meant",
            "física c: a advecção lê u só ao longo de x: faltam velocity_y, velocity_z, que ficam "
            "em zero; dê velocity_y: {expression: u_y}, velocity_z: {expression: u_z}, ou 0 m/s "
            "se for essa a intenção",
        ),
        (
            "coupling k: my reactions.yml has species bound to no physics: E, P; give the physics "
            "that solves the concentration of each one, species: {E: physics label, ...}",
            "acoplamento k: my reactions.yml tem espécies sem física: E, P; diga a física que "
            "resolve a concentração de cada uma, species: {E: nome da física, ...}",
        ),
        (
            "coupling k: the rates depend on the temperature: bind a physics that solves it to "
            "the role heat (which gets the heat of reaction) or temperature (which does not), or "
            "give temperature: 350 K",
            "acoplamento k: as taxas dependem da temperatura: ligue a física que a resolve ao "
            "papel heat (que recebe o calor de reação) ou temperature (que não o recebe), ou dê "
            "temperature: 350 K",
        ),
        (
            "state variable peak: the maximum has the dimension of dimensionless, not that of V/m",
            "variável de estado peak: maximum tem a dimensão de dimensionless, e não a de V/m",
        ),
        (
            "state variable dose: the rate has the dimension of V/m, not that of J/m^3 per second",
            "variável de estado dose: rate tem a dimensão de V/m, e não a de J/m^3 por segundo",
        ),
        *(
            (
                f"{name}: cannot read file: No such file or directory",
                f"{name}: não foi possível ler o arquivo: o arquivo não existe",
            )
            for name in ("300 K", "reactions.yml", r"C:\my models\a.yml", "../sub dir/a b.yml")
        ),
        (
            "'1,5 mm' has a comma: use a point for decimals: 1.5 mm",
            "'1,5 mm' tem vírgula: use ponto nos decimais: 1.5 mm",
        ),
        (
            "'1,500' has a comma: use a point for decimals, 1.500, and nothing between "
            "thousands, 1500",
            "'1,500' tem vírgula: use ponto nos decimais, 1.500, e nada entre os milhares, 1500",
        ),
        (
            "'1.000,5' has a comma: use a point for decimals, as in 1.5, and nothing between "
            "thousands",
            "'1.000,5' tem vírgula: use ponto nos decimais, como em 1.5, e nada entre os milhares",
        ),
        # The powers as the check writes them, and as the interface does.
        (
            "convection: h must have the dimension of 'W/(m**2*K)', got 5",
            "convection: h deve ter a dimensão de 'W/(m**2*K)'; recebido 5",
        ),
        (
            "convection: h must have the dimension of 'W/(m^2*K)', got 5 m^2",
            "convection: h deve ter a dimensão de 'W/(m^2*K)'; recebido 5 m^2",
        ),
    ],
)
def test_a_message_is_told_in_the_language(english: str, expected: str) -> None:
    assert in_language(english) == expected


@pytest.mark.usefixtures("portuguese")
@pytest.mark.parametrize(
    "name",
    [
        "'{0}'",
        "'{x!r} {'",
        "'has no material (needs'",
        "'a; did you mean b?'",
        "'or, then none'",
        '"it\'s"',
        r"'a \' b'",
        "'chapa única'",
        "none",
        "{0}",
    ],
)
def test_a_strange_name_is_copied_as_it_is(name: str) -> None:
    english = f"unknown parameter {name}; parameters: k, {name}; did you mean {name}?"
    assert in_language(english) == (
        f"o parâmetro {name} não existe; parâmetros: k, {name}; você quis dizer {name}?"
    )


@pytest.mark.usefixtures("portuguese")
@pytest.mark.parametrize(
    "message",
    [
        "something that no one has translated",
        "physics heat: something that no one has translated",
        "unknown parameter 'a'; parameters: k; something else",
        "Field required, and more",
        "a.yml: cannot write file: something that no one has translated",
        "a região wall não tem material",
        "",
    ],
)
def test_what_is_not_all_known_stays_in_english(message: str) -> None:
    assert in_language(message) == message


def test_a_message_read_in_two_ways_stays_in_english() -> None:
    texts = {"{0} of b": "b tem {0}", "a of {0}": "{0} com a"}
    said = Messages(texts, lambda word: word)
    assert said.translate("a of b") is None
    assert said.translate("c of b") == "b tem c"


def test_the_places_are_in_order() -> None:
    with pytest.raises(ValueError, match="in this order"):
        Messages({"{1} of {0}": ""}, lambda word: word)


def test_a_module_without_messages_is_left_in_english() -> None:
    assert read(["no_such_package:locales", "omphys_gui:nowhere", "omphys_gui:"], "pt_BR") == {}


def test_in_english_nothing_changes() -> None:
    finding = Finding(Severity.ERROR, "Field required", ("mesh",), 3)
    assert translated([finding]) == (finding,)
    assert in_language("Field required") == "Field required"


@pytest.mark.usefixtures("portuguese")
def test_a_finding_keeps_what_the_check_said() -> None:
    known = Finding(Severity.ERROR, "Field required", ("mesh",), 3, 4, "more")
    other = Finding(Severity.NOTE, "no one has translated this")
    told, same = translated([known, other])
    assert (told.message, told.detail) == ("campo obrigatório", "Field required\nmore")
    assert (told.path, told.line, told.column) == (("mesh",), 3, 4)
    assert same is other


@pytest.mark.usefixtures("portuguese")
def test_real_errors_are_told_and_many_of_them_quickly() -> None:
    wrong = "".join(f"  p{n}: {{type: nope{n}, regions: [r{n}]}}\n" for n in range(300))
    result = validate(f"schema_version: 2\nname: m\nmeshx: 1\nphysics:\n{wrong}")
    assert len(result.findings) >= 2
    start = time.perf_counter()
    told = translated(result.findings)
    seconds = time.perf_counter() - start
    assert all(new.message != old.message for new, old in zip(told, result.findings, strict=True))
    assert seconds < 2.0, f"{len(told)} findings took {seconds:.2f} s"


@pytest.mark.usefixtures("portuguese")
def test_what_is_missing_is_still_found_in_a_translated_check() -> None:
    from omphys.interfaces.api import model_schema
    from omphys_gui.model.missing import explained
    from omphys_gui.model.schema import SchemaIndex

    data = {
        "schema_version": 2,
        "name": "m",
        "geometry": {"space": "2d", "regions": ["wall"], "boundaries": ["hot"]},
        "physics": {"heat": {"type": "heat_transfer"}},
        "studies": {"s": {"steps": [{"type": "stationary"}]}},
    }
    result = validate(json.dumps(data))
    schema: Any = model_schema(modules=True, language="pt_BR")
    found = translated(explained(result.findings, SchemaIndex(schema), data, lambda _: None))
    assert 'Adicionar um material para a região "wall"' in [item.message for item in found]


@pytest.mark.usefixtures("portuguese")
def test_the_names_of_the_results_are_told_and_those_of_the_user_are_not() -> None:
    from omphys_gui.model.messages import field_words

    assert field_words("electric_field_norm") == "módulo do campo elétrico"
    assert field_words("cauchy_stress_xx") == "tensão de Cauchy xx"
    assert field_words("peak_field") == "peak field"


@pytest.mark.usefixtures("portuguese")
def test_the_tables_tell_the_names_of_the_modules_and_keep_those_of_the_user() -> None:
    from omphys_gui.model.plots import quantity_tables

    place = {"study": "s", "step": 1, "physics": "p", "region": "r", "value": 1.0}
    names = ["heat_flow", "membrane_frac_D2", "s_11_db", "force_x"]
    (table,) = quantity_tables({"region_quantities": [{**place, "name": n} for n in names]})
    assert [row[3] for row in table.rows] == names  # as a file has them
    assert [table.names["quantity"][name] for name in names] == [
        "fluxo de calor",
        "membrane_frac_D2",
        "S11 em dB",
        "força x",
    ]
    mode = {"study": "static", "step": 1, "physics": "p", "mode": 1, "flag": "static"}
    quantity = {"quantities": ["quality_factor"], "quality_factor": 9.0}
    (modes,) = quantity_tables({"modes": [mode, {**mode, **quantity}]})
    assert modes.names["flag"] == {"static": "estático"}
    assert "static" not in modes.words  # the study keeps its name
    assert modes.labels[-1] == "fator de qualidade"
    assert modes.header[-1] == "quality_factor"


@pytest.mark.usefixtures("portuguese")
def test_messages_in_a_row_are_told_when_all_are_known() -> None:
    start = "the preCICE configuration C:\\my models\\a.xml does not fit the model: "
    one = "participant A provides no mesh 'M' (interface i); meshes: N"
    two = "participant A must write 'T' on mesh N, but interface i does not"
    told = in_language(f"{start}{one}; {two}")
    assert told.startswith("a configuração do preCICE C:\\my models\\a.xml não combina")
    assert told.count("; ") == 2
    assert in_language(f"{start}{one}; something else") == f"{start}{one}; something else"


@pytest.mark.usefixtures("portuguese")
@pytest.mark.parametrize(
    ("english", "expected"),
    [
        (
            "physics heat: Newton's method did not converge (PETSc reason -5, 50 iterations); try "
            "a closer initial value, more iterations (solver.max_iterations) or, in a transient "
            "step, a smaller time step",
            "física heat: o método de Newton não convergiu (motivo -5 do PETSc, 50 iterações); "
            "tente um valor inicial mais próximo, mais iterações (solver.max_iterations) ou, num "
            "passo transiente, um passo de tempo menor",
        ),
        (
            "heat.temperature 280 to 400 K in material water (regions a, b) left the table of "
            "density (300 to 380 K); end values held (s, step 1)",
            "heat.temperature de 280 a 400 K (material water; regiões a, b) saiu da tabela de "
            "density (300 a 380 K); valem os valores das pontas (s, passo 1)",
        ),
        (
            "physics heat on regions a, b only (100 cells); cut faces 0.25 m^2, insulated; "
            "one-sided interfaces I 0.1 m^2 (side a), J 1 face (side b)",
            "física heat só nas regiões a, b (100 células); faces de corte: 0.25 m^2, isoladas; "
            "interfaces de um lado só: I 0.1 m^2 (lado a), J 1 face (lado b)",
        ),
        (
            "a 2d_axisymmetric geometry must lie at r >= 0 (x is the radius); my part.step "
            "reaches r = -1 m",
            "uma geometria 2d_axisymmetric deve ficar em r >= 0 (x é o raio); my part.step chega "
            "a r = -1 m",
        ),
    ],
)
def test_what_a_run_says_is_told_sentence_by_sentence(english: str, expected: str) -> None:
    assert of_run(english) == expected


@pytest.mark.usefixtures("portuguese")
def test_a_sentence_that_is_not_known_keeps_the_whole_message_of_a_run_in_english() -> None:
    message = "physics heat: SUPG off; the solver is having a bad day"
    assert of_run(message) == message


@pytest.mark.usefixtures("portuguese")
def test_the_lines_of_another_program_are_kept_below_the_message() -> None:
    told = of_run("FreeCAD ended without a result (C:/a b/freecadcmd.exe)\n  Fatal: no display")
    first, second = told.splitlines()
    assert first == "o FreeCAD terminou sem resultado (C:/a b/freecadcmd.exe)"
    assert second == "  Fatal: no display"


def test_the_notes_in_the_output_of_a_run_are_told_and_its_other_lines_are_not() -> None:
    note = "    note: plots not drawn (--no-plots)"
    assert log_line(note) == note
    language.use("pt_BR")
    try:
        assert log_line(note) == "    nota: gráficos não desenhados (--no-plots)"
        assert log_line("study s: 1 step") == "study s: 1 step"
    finally:
        language.use(language.ENGLISH)


@pytest.mark.parametrize("code", ["pt_BR", "es"])
def test_what_is_read_at_one_temperature_is_told_in_the_language(code: str) -> None:
    """Every sentence of ADR 0094, whole: one left in English would leave the message so."""
    steel = "material metals/carbon_steel_aisi_1020: "
    why = (
        "; no physics of the model calculates the temperature, and material_temperature of "
        "physics solid sets another"
    )
    for said in (
        f"{steel}youngs_modulus = 2.12e+11 Pa at 20 degC{why}",
        f"{steel}thermal_conductivity = [1 W/(m*K), 2 W/(m*K)] at 20 degC{why}",
        f"{steel}poissons_ratio = 0.294, the value of its table at 21.1 degC, used at 20 "
        f"degC{why}",
        f"{steel}youngs_modulus has a table from 20 degC to 600 degC, and physics solid reads it "
        "at 700 degC; give the physics a material_temperature within the table, or the property "
        "one value in this material",
        "physics solid: material_temperature is for a model that does not calculate the "
        "temperature, and this one has temperature, which the tables of the materials follow; "
        "take material_temperature out",
        "region beam: physics solid reads its material at 20 degC and physics electric at 100 "
        "degC; give both the same material_temperature",
        "physics solid: material_temperature changes nothing, because no property that the "
        "physics reads is tabulated in the temperature",
        f"{steel}density is read at 400 degC, and it is valid from 20 degC to 20 degC",
    ):
        told = messages._messages(code).told(said)
        assert told is not None and told != said, said
