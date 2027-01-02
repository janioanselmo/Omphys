"""What ``omphys validate`` takes and refuses in conditions that read fields (ADR 0018)."""

from pathlib import Path

import pytest

from omphys.interfaces.api import validate

MODEL = """\
schema_version: 1
name: wall
geometry:
  space: 1d
  regions: [cover, metal]
  boundaries: [hot, cold]
  interfaces:
    face: {between: [cover, metal]}
  source:
    primitive: interval
    layers: {cover: 10 mm, metal: 20 mm}
    sides: {hot: xmin, cold: xmax}
mesh: {max_size: 2 mm}
materials:
  m:
    regions: [cover, metal]
    properties:
      thermal_conductivity: 2 W/(m*K)
      density: 1 kg/m^3
      heat_capacity: 1 J/(kg*K)
      diffusivity: 1e-8 m^2/s
physics:
  heat:
    type: heat_transfer
    initial: {temperature: 300 K}
    boundary_conditions:
      - {type: temperature, boundaries: [hot, cold], temperature: 300 K}
  species:
    type: species_transport
    initial: {concentration: 0 mol/m^3}
    boundary_conditions:
      - {type: concentration, boundaries: hot, concentration: {expression: "FIXED"}}
      - {type: molar_flux, boundaries: cold, molar_flux: {expression: "FLUX"}}
studies:
  main: {steps: [{type: stationary}]}
"""
SIEVERTS = "2[mol/m^3/Pa^0.5]*exp(-3000[K]/temperature)*sqrt(400[Pa])"
RECOMBINATION = "-3[m^4/mol/s]*exp(-10[K]/temperature)*concentration^2"
FEEDBACK = (
    "    sources: [{type: heat_source, power_density: {expression: '1[W/mol]*concentration'}}]"
)
CONTACT = "- {type: thermal_contact, boundaries: face, contact_resistance: 1e-3 m^2*K/W}"
TRANSIENT = "{type: transient, span: {end: 1 s, step: 0.1 s}}"


def _problems(tmp_path: Path, *changes: tuple[str, str]) -> list[str]:
    text = MODEL
    for old, new in (*changes, ("FIXED", SIEVERTS), ("FLUX", RECOMBINATION)):
        assert old in text or old in ("FIXED", "FLUX")
        text = text.replace(old, new, 1)
    path = tmp_path / "model.yaml"
    path.write_text(text, encoding="utf-8")
    return [str(p) for p in validate(path).problems]


@pytest.mark.parametrize(
    "changes",
    [
        (),
        (("  species:\n", FEEDBACK + "\n  species:\n"),),
        (("boundaries: hot, conc", "boundaries: face, conc"),),
        (("1e-8 m^2/s", "0 m^2/s"), ("{type: stationary}", TRANSIENT)),
        (  # both sides of the face hold one temperature; the contact is elsewhere for the species
            ("  species:\n", f"      {CONTACT}\n  species:\n"),
        ),
    ],
    ids=["both", "two-way", "interface", "no diffusion", "contact elsewhere"],
)
def test_what_is_taken(tmp_path: Path, changes: tuple[tuple[str, str], ...]) -> None:
    assert _problems(tmp_path, *changes) == []


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ((("FIXED", "2*concentration"),), "may not read the concentration it fixes"),
        ((("FIXED", "2[mol/m^3/K]*temperatur"),), "temperatur"),
        ((("FLUX", "-3[m/s]*concentration^2"),), "molar_flux must have the dimension"),
        (
            (
                ("boundaries: hot, conc", "boundaries: face, conc"),
                ("  species:\n", f"      {CONTACT}\n  species:\n"),
            ),
            "which side's value",
        ),
        (
            (
                ("  species:\n", FEEDBACK + "\n  species:\n"),
                ("{type: stationary}", "{type: stationary, coupling_strategy: monolithic}"),
            ),
            "the prescribed concentration reads temperature, solved in the same coupled group",
        ),
        (
            (("1e-8 m^2/s", "0 m^2/s"),),
            "diffusivity is 0 in cover, metal, and study main, step 1 solves the physics without "
            "a storage term, so nothing determines the field there; use a transient step, or ",
        ),
        (
            (
                (
                    "    initial: {concentration",
                    "    sources: [{type: diffusion, regions: metal, diffusivity: 0 m^2/s}]\n"
                    "    initial: {concentration",
                ),
                ("{type: stationary}", TRANSIENT),
            ),
            "diffusivity is 0 in metal and not in the other regions of the physics",
        ),
        ((("1e-8 m^2/s", "-1 m^2/s"),), "diffusivity must be at least 0"),
        (
            (
                (
                    "    initial: {concentration",
                    "    sources: [{type: diffusion, diffusivity: 0 m^2/s}]\n"
                    "    initial: {concentration",
                ),
            ),
            "source diffusion: diffusivity is 0 in cover, metal, and study main, step 1",
        ),
    ],
)
def test_what_is_refused(
    tmp_path: Path, changes: tuple[tuple[str, str], ...], expected: str
) -> None:
    problems = _problems(tmp_path, *changes)
    assert any(expected in p for p in problems), problems


GLOBAL = "global_variables: {held: {unit: mol/m^3, initial: 1 mol/m^3}}"
STATE = (
    "state_variables: {{held: {{physics: {}, unit: mol/m^3, initial: 1 mol/m^3, "
    "rate: '0[mol/m^3/s]'}}}}"
)


@pytest.mark.parametrize(
    ("declared", "what"),
    [
        (GLOBAL, "a global variable"),
        (STATE.format("species"), "a state variable"),
        (STATE.format("heat"), "a state variable"),
    ],
    ids=["global", "own state", "state of another"],
)
def test_a_fixed_value_that_reads_a_variable_of_the_model_is_refused(
    tmp_path: Path, declared: str, what: str
) -> None:
    """The solver does not give it to an essential condition; a flux may read it."""
    more = (("studies:", declared + "\nstudies:"), ("{type: stationary}", TRANSIENT))
    [problem] = _problems(tmp_path, *more, ("FIXED", "2*held"))
    assert f"concentration: the value may not read held, {what}; it may vary in space" in problem
    assert "boundary_conditions[0].concentration" in problem
    assert _problems(tmp_path, *more, ("FLUX", "-1e-3[m/s]*held")) == []


PARTS = "two different parts of the regions"
OUTSIDE = "reads temperature in metal, but temperature is solved by physics heat only in cover"


@pytest.mark.parametrize(
    ("conditions", "expected"),
    [
        (((" hot, conc", " face, conc"), ("FLUX", "1[mol/m^3/s]*x")), OUTSIDE),
        (
            (
                (" hot, conc", " cold, conc"),
                (" cold, mol", " face, mol"),
                ("FLUX", "1[mol/m^3/s]*x"),
            ),
            PARTS,
        ),
        (((" hot, conc", " face, conc"), ("FIXED", "2[mol/m^4]*x")), PARTS),
    ],
    ids=["concentration, interface", "concentration, outer", "molar flux, outer"],
)
def test_a_field_solved_in_another_part_is_refused(
    tmp_path: Path, conditions: tuple[tuple[str, str], ...], expected: str
) -> None:
    """Heat in one layer and the species in the other: refused as by the run (ADR 0025)."""
    problems = _problems(
        tmp_path,
        ("boundaries: [hot, cold], temperature", "boundaries: hot, temperature"),
        ("type: heat_transfer\n", "type: heat_transfer\n    regions: cover\n"),
        ("type: species_transport\n", "type: species_transport\n    regions: metal\n"),
        *conditions,
    )
    assert len(problems) == 1, problems
    assert expected in problems[0]


def _with_partition(tmp_path: Path, given: str, *changes: tuple[str, str]) -> list[str]:
    line = f"      - {{type: partition, boundaries: face, partition_coefficient: {given}}}\n"
    return _problems(tmp_path, *changes, ("studies:\n", f"{line}studies:\n"))


@pytest.mark.parametrize(
    "given",
    [
        "0.2",
        "0.2, transfer_coefficient: 1 mm/s",
        '{expression: "4*exp(-1500[K]/temperature)"}',
        '4, transfer_coefficient: {expression: "1e-6[m/s/K]*temperature"}',
    ],
)
def test_partitions_taken(tmp_path: Path, given: str) -> None:
    assert _with_partition(tmp_path, given) == []


def test_a_partition_beside_a_layer_without_diffusion(tmp_path: Path) -> None:
    """The concentration is broken there: the still layer is its own field (ADR 0070)."""
    still = "    sources: [{type: diffusion, regions: metal, diffusivity: 0 m^2/s}]\n"
    changes = (
        ("    initial: {concentration", still + "    initial: {concentration"),
        ("{type: stationary}", TRANSIENT),
    )
    assert _with_partition(tmp_path, "0.2", *changes) == []


@pytest.mark.parametrize(
    ("given", "changes", "expected"),
    [
        ("0", (), "partition_coefficient must be greater than 0"),
        ("2 mol", (), "partition_coefficient must have the dimension"),
        ("2, transfer_coefficient: 0 m/s", (), "transfer_coefficient must be greater than 0"),
        ('{expression: "concentration/1[mol/m^3]"}', (), "which side's value"),
        (
            '{expression: "temperature/300[K]"}',
            (("  species:\n", f"      {CONTACT}\n  species:\n"),),
            "which side's value",
        ),
        (
            "2",
            (
                (
                    "    initial: {concentration",
                    "    sources:\n"
                    "      - {type: immobile_exchange, field: held, capacity: 1 mol/m^3,\n"
                    "         capture_constant: 1 m^3/mol/s, release_constant: 1 1/s}\n"
                    "    initial: {concentration",
                ),
            ),
            "not available with an immobile_exchange source",
        ),
        ("2", (("boundaries: hot, conc", "boundaries: face, conc"),), "face"),
    ],
)
def test_partitions_refused(
    tmp_path: Path, given: str, changes: tuple[tuple[str, str], ...], expected: str
) -> None:
    problems = _with_partition(tmp_path, given, *changes)
    assert any(expected in p for p in problems), problems
