"""The translator's output is a valid Omphys model, as Omphys itself sees it.

The add-on never imports omphys, but its tests may: here the YAML written by
the add-on goes through ``omphys validate`` (the API), so units written as
text (``W/m/K``, ``W/kg*(lb/ft^3)``...), names and structure are checked by the
real schema and the real heat transfer physics. ``validate`` does not open the
mesh file, so no ``.msh`` is needed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from omphys_freecad.translator import Translation, translate
from omphys_freecad.yamlio import dump_yaml

api = pytest.importorskip("omphys.interfaces.api")


def _validate(tmp_path: Path, translation: Translation) -> Any:
    assert translation.ok, translation.errors
    path = tmp_path / "model.yaml"
    path.write_text(dump_yaml(translation.model, "written by a test"), encoding="utf-8")
    return api.validate(path)


def _every_condition(fc: Any, box: Any) -> list[Any]:
    return [
        fc.temperature("ConstraintTemperature", [(box, ("Face1",))], 373.15),
        fc.heat_flux(
            "ConstraintHeatflux",
            [(box, ("Face2",))],
            "Flux",
            DistributedHeatFlux=fc.Quantity(500.0, "W/m^2"),
        ),
        fc.heat_flux(
            "ConstraintHeatflux001",
            [(box, ("Face3", "Face4"))],
            "Convection",
            FilmCoef=fc.Quantity(25.0, "W/(m^2*K)"),
            AmbientTemp=fc.Quantity(293.15, "K"),
        ),
        fc.heat_flux(
            "ConstraintHeatflux002",
            [(box, ("Face5",))],
            "Radiation",
            Emissivity=0.7,
            AmbientTemp=fc.Quantity(293.15, "K"),
        ),
    ]


def test_a_steady_model_with_every_condition_is_valid(fc: Any, tmp_path: Path) -> None:
    box = fc.Part()
    source = fc.body_heat(
        "ConstraintBodyHeatSource",
        [(box, ("Solid1",))],
        "Total Power",
        TotalPower=fc.Quantity(2.0, "W"),
    )
    members = [
        fc.mesh(box),
        fc.material(refs=[(box, ("Solid1",))]),
        *_every_condition(fc, box),
        source,
        fc.initial(),
    ]
    report = _validate(tmp_path, translate(members, fc.solver(ElementDegree=2), name="plate"))
    assert report.ok, report.problems


def test_a_transient_model_with_amplitudes_and_two_materials_is_valid(
    fc: Any, tmp_path: Path
) -> None:
    box = fc.Part(count=2)
    copper = fc.material(
        "Copper",
        refs=[(box, ("Solid1",))],
        card={
            "Name": "Copper",
            "ThermalConductivity": "401 W/m/K",
            "Density": "8.96 g/cm^3",
            "SpecificHeat": "385 J/kg/K",
        },
    )
    other = fc.material(
        "Other",
        card={
            "ThermalConductivity": "1 W/m/K",
            "Density": "100 lb/ft^3",  # kept for pint: W/kg*(lb/ft^3)
            "SpecificHeat": "1000 J/kg/K",
        },
    )
    flux = fc.heat_flux(
        "ConstraintHeatflux",
        [(box, ("Face2",))],
        "Flux",
        DistributedHeatFlux=fc.Quantity(1000.0, "W/m^2"),
        EnableAmplitude=True,
        AmplitudeValues=["0, 0", "60, 1"],
    )
    source = fc.body_heat(
        "ConstraintBodyHeatSource",
        [],
        "Dissipation Rate",
        DissipationRate=fc.Quantity(0.5, "W/kg"),
        EnableAmplitude=True,
        AmplitudeValues=["0, 1", "30, 0"],
    )
    solver = fc.solver(
        AnalysisType="Transient",
        EndTime=fc.Quantity(120.0, "s"),
        TimeStep=fc.Quantity(2.0, "s"),
        TimeScheme="Crank-Nicolson",
        OutputEvery=5,
    )
    members = [
        fc.mesh(box),
        copper,
        other,
        fc.temperature("ConstraintTemperature", [(box, ("Face1",))], 300.0),
        flux,
        source,
        fc.initial(300.0),
    ]
    report = _validate(tmp_path, translate(members, solver, name="two blocks"))
    assert report.ok, report.problems
