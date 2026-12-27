"""Adaptive mesh for several physics (ADR 0062), against exact solutions.

Joule heating and thermal expansion, one way and both ways, in 2D, 3D and axisymmetric.
Each physics has its own error and has to reach the target. The whole study is in
``benchmarks/verification/adaptive_mesh``.
Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import math
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

sys.path.insert(
    0, str(Path(__file__).resolve().parents[4] / "benchmarks" / "verification" / "adaptive_mesh")
)

from chain_cases import Chain, chain_text, solve_chain

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
SETTINGS = "target_energy_error: 1e-4, max_cells: 1500, marking: {}"


@pytest.mark.parametrize(
    "chain",
    [
        Chain("corner"),
        Chain("smooth", (1, 1, 1)),
        Chain("parts"),
        Chain("corner", both_ways=True),
        Chain("corner", both_ways=True, strategy="monolithic"),
    ],
    ids=["joule", "joule-expansion", "part-of-the-regions", "both-ways", "monolithic"],
)
def test_every_physics_has_the_best_rate(
    write_model: Write, shared_dir: Path, chain: Chain
) -> None:
    rounds, manifest = solve_chain(
        write_model, shared_dir / "out", chain, settings=SETTINGS.format(0.5)
    )
    for found in rounds.values():
        assert found.rate > 0.47
        assert all(0.68 < value < 1.15 for value in found.efficiency)
    last = manifest["engine"]["adaptive"]["rounds"][-1]
    assert set(last["physics"]) == set(rounds)
    each = [entry["estimated_relative_energy_error"] for entry in last["physics"].values()]
    assert last["estimated_relative_energy_error"] == max(each)
    assert last["unknowns"] == sum(found.unknowns[-1] for found in rounds.values())
    assert not any("inherits" in note for note in manifest["engine"].get("notes", ()))


def test_uniform_refinement_is_slower_for_the_singular_potential(
    write_model: Write, shared_dir: Path
) -> None:
    rounds, _ = solve_chain(
        write_model, shared_dir / "out", Chain("corner"), settings=SETTINGS.format(1)
    )
    assert 0.3 < rounds["electric"].rate < 0.38


def errors(entry: dict[str, Any]) -> tuple[float, ...]:
    """Cells of a round and the estimated relative error of each physics."""
    each = entry["physics"].values()
    return entry["cells"], *(p["estimated_relative_energy_error"] for p in each)


def test_the_units_do_not_choose_the_cells(write_model: Write, shared_dir: Path) -> None:
    """Energies 1e13 and 1e28 times larger: the same meshes."""
    settings = "target_energy_error: 0.06"
    found = []
    for name, chain in (
        ("one", Chain("corner")),
        ("other", Chain("corner", volts=1e3, conductivity=1e7, thermal=1e-2)),
    ):
        _, manifest = solve_chain(write_model, shared_dir / name, chain, settings=settings)
        found.append(manifest["engine"]["adaptive"])
    assert all(entry["target_reached"] for entry in found)
    one, other = ([errors(entry) for entry in f["rounds"]] for f in found)
    assert len(one) > 2
    for before, after in zip(one, other, strict=True):
        assert after == pytest.approx(before, rel=1e-6)
    assert max(one[-1][1:]) <= 0.06


def test_an_axisymmetric_chain(write_model: Write, shared_dir: Path) -> None:
    rounds, _ = solve_chain(
        write_model, shared_dir / "out", Chain("axis", (1, 1, 1)), settings=SETTINGS.format(0.5)
    )
    for found in rounds.values():
        assert found.rate > 0.47
        assert all(0.7 < value < 1.15 for value in found.efficiency)


def test_a_chain_in_3d(write_model: Write, shared_dir: Path) -> None:
    """The meshes depend on the number of processes: edges of equal length split by number."""
    settings = "target_energy_error: 1e-4, max_cells: 9000"
    rounds, _ = solve_chain(
        write_model, shared_dir / "out", Chain("point", (1, 1, 1)), settings=settings
    )
    for found in rounds.values():
        assert found.rate > 0.31  # at best 1/3
        assert all(0.6 < value < 1.1 for value in found.efficiency[1:])


def test_close_to_a_runaway_the_estimate_is_low(write_model: Write, shared_dir: Path) -> None:
    """At 80 % of the squared voltage of the runaway: right again as the mesh is refined."""
    chain = Chain("runaway", strategy="monolithic", fraction=0.8)
    settings = "target_energy_error: 1e-4, max_cells: 4000, marking: 1"
    rounds, _ = solve_chain(write_model, shared_dir / "out", chain, 0.1, settings)
    first, *_, last = rounds["heat"].efficiency
    assert first < 0.75
    assert last > 0.92


def test_what_richer_elements_inherit_is_noted(write_model: Write, shared_dir: Path) -> None:
    """A P3 temperature heated by a P1 potential: its estimate misses most of its error."""
    rounds, manifest = solve_chain(
        write_model, shared_dir / "out", Chain("smooth", (1, 3)), settings=SETTINGS.format(0.5)
    )
    assert rounds["heat"].efficiency[-1] < 0.2
    [note] = [n for n in manifest["engine"]["notes"] if "inherits" in n]
    assert "physics heat does not include what it inherits from physics electric" in note
    last = manifest["engine"]["adaptive"]["rounds"][-1]  # the potential decides when to stop
    potential = last["physics"]["electric"]["estimated_relative_energy_error"]
    assert last["estimated_relative_energy_error"] == potential
    true = rounds["heat"].errors[-1] / rounds["heat"].estimates[-1]
    assert true * last["physics"]["heat"]["estimated_relative_energy_error"] < 0.1 * potential


def test_a_stiffness_that_follows_the_temperature(write_model: Write, shared_dir: Path) -> None:
    """Tables of equal values give the meshes and the estimates of the constants."""
    text = chain_text(Chain("smooth", (1, 1, 1)), 0.5, "target_energy_error: 0.15")
    tables = text
    for key, value in (("youngs_modulus", "1.0 Pa"), ("poissons_ratio", "0.3")):
        assert f"{key}: {value}" in text
        table = f"{{table: {{temperature: [250 K, 350 K], value: [{value}, {value}]}}}}"
        tables = tables.replace(f"{key}: {value}", f"{key}: {table}")
    found = []
    for name, model in (("constant", text), ("tables", tables)):
        report = run(write_model(name, model), shared_dir / name)
        assert report.ok, report.problems
        found.append([errors(entry) for entry in report.manifest["engine"]["adaptive"]["rounds"]])
    assert len(found[0]) > 1
    for constant, table_ in zip(*found, strict=True):
        assert table_ == pytest.approx(constant, rel=1e-6)


def test_a_uniform_temperature_has_no_error(write_model: Write, shared_dir: Path) -> None:
    """The bar between rigid walls: round-off over round-off used to never reach a target."""
    example = Path(__file__).resolve().parents[4] / "examples/multiphysics/thermal_stress_bar"
    text = (example / "model.yaml").read_text(encoding="utf-8")
    plain = "mesh:\n  max_size: 10 mm\n"
    assert plain in text
    text = text.replace(plain, plain + "  adaptive: {target_energy_error: 0.01, max_rounds: 2}\n")
    report = run(write_model("bar", text), shared_dir / "bar")
    assert report.ok, report.problems
    found = report.manifest["engine"]["adaptive"]
    assert found["target_reached"]
    assert len(found["rounds"]) == 1


def test_curved_cells_between_two_electrodes(write_model: Write, shared_dir: Path) -> None:
    """Joule heating between circles, in P2: the heat that leaves is the heat made."""
    text = chain_text(Chain("ring", (2, 2)), 0.5, "target_energy_error: 0.01")
    text = text.replace("mesh: {", "mesh: {geometric_order: 2, ").replace(
        "output: {formats: []}",
        "output:\n  formats: []\n  region_integrals:\n"
        '    made: {expression: "1[S/m]*norm(grad(electric_potential))^2", physics: electric}',
    )
    report = run(write_model("ring", text), shared_dir / "out")
    assert report.ok, report.problems
    manifest = report.manifest
    assert manifest["engine"]["adaptive"]["target_reached"]
    assert len(manifest["engine"]["adaptive"]["rounds"]) > 1
    exact = 2 * math.pi * math.log(1 / 0.2)
    [made] = [q["value"] for q in manifest["region_quantities"] if q["region"] is None]
    leaves = sum(q["value"] for q in manifest["boundary_quantities"] if q["physics"] == "heat")
    assert made == pytest.approx(exact, rel=2e-4)
    assert abs(leaves) == pytest.approx(made, rel=1e-6)
