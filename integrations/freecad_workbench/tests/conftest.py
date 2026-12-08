"""Fake FreeCAD FEM objects: the attributes the translator reads, nothing more.

Each fake carries the property names of FreeCAD 26.3 (``References``,
``ConstraintType``, ``DistributedHeatFlux``...). ``Quantity.getValueAs`` only
answers in the unit the quantity was made with, so a test fails if the
translator asks for a different unit than the one FreeCAD documents.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import pytest


@dataclass
class Quantity:
    value: float
    unit: str

    def getValueAs(self, unit: str) -> SimpleNamespace:  # noqa: N802 - FreeCAD's name
        assert unit == self.unit, f"asked for {unit!r}, the property is in {self.unit!r}"
        return SimpleNamespace(Value=self.value)


class Part:
    """A Part feature with ``count`` solids of ``solid_volume`` mm^3 each."""

    def __init__(self, name: str = "Box", count: int = 1, solid_volume: float = 1000.0) -> None:
        self.Name = name
        self.Label = name
        self.TypeId = "Part::Feature"
        self.Shape = SimpleNamespace(Solids=[object()] * count, Volume=count * solid_volume)
        self._solid_volume = solid_volume

    def getSubObject(self, sub: str) -> SimpleNamespace:  # noqa: N802 - FreeCAD's name
        assert sub.startswith("Solid")
        return SimpleNamespace(Volume=self._solid_volume)


def fem(type_id: str, name: str, python: bool = False, **props: Any) -> SimpleNamespace:
    """A FEM object; Python objects carry their type in ``Proxy.Type``."""
    obj = SimpleNamespace(Name=name, Label=props.pop("Label", name), **props)
    if python:
        obj.Proxy = SimpleNamespace(Type=type_id)
        obj.TypeId = "App::FeaturePython"
    else:
        obj.TypeId = type_id
    return obj


class Builders:
    Quantity = Quantity
    Part = Part

    @staticmethod
    def mesh(part: Part, **props: Any) -> SimpleNamespace:
        return fem("Fem::FemMeshGmsh", "FEMMeshGmsh", python=True, Shape=part, **props)

    @staticmethod
    def material(
        name: str = "MaterialSolid",
        refs: list[tuple[Any, tuple[str, ...]]] | None = None,
        card: dict[str, str] | None = None,
    ) -> SimpleNamespace:
        default = {
            "Name": "Aluminium",
            "ThermalConductivity": "237 W/m/K",
            "Density": "2700 kg/m^3",
            "SpecificHeat": "900 J/kg/K",
        }
        return fem(
            "Fem::MaterialCommon",
            name,
            python=True,
            References=refs or [],
            Material=default if card is None else card,
        )

    @staticmethod
    def temperature(name: str, refs: list[Any], kelvin: float = 373.15, **props: Any) -> Any:
        return fem(
            "Fem::ConstraintTemperature",
            name,
            References=refs,
            ConstraintType=props.pop("ConstraintType", "Temperature"),
            Temperature=Quantity(kelvin, "K"),
            ConcentratedHeatFlux=Quantity(0.0, "W"),
            EnableAmplitude=props.pop("EnableAmplitude", False),
            AmplitudeValues=props.pop("AmplitudeValues", ["0, 0", "1, 1"]),
            **props,
        )

    @staticmethod
    def heat_flux(name: str, refs: list[Any], kind: str, **props: Any) -> Any:
        values: dict[str, Any] = {
            "DistributedHeatFlux": Quantity(0.0, "W/m^2"),
            "FilmCoef": Quantity(0.0, "W/(m^2*K)"),
            "AmbientTemp": Quantity(293.15, "K"),
            "Emissivity": 0.0,
            "CavityRadiation": False,
            "EnableAmplitude": False,
            "AmplitudeValues": ["0, 0", "1, 1"],
        }
        values.update(props)
        return fem("Fem::ConstraintHeatflux", name, References=refs, ConstraintType=kind, **values)

    @staticmethod
    def initial(kelvin: float = 293.15, **props: Any) -> Any:
        return fem(
            "Fem::ConstraintInitialTemperature",
            "ConstraintInitialTemperature",
            References=props.pop("References", []),
            InitialTemperature=Quantity(kelvin, "K"),
            EnableFinalTemperature=props.pop("EnableFinalTemperature", False),
            **props,
        )

    @staticmethod
    def body_heat(name: str, refs: list[Any], mode: str, **props: Any) -> Any:
        values: dict[str, Any] = {
            "DissipationRate": Quantity(0.0, "W/kg"),
            "TotalPower": Quantity(0.0, "W"),
            "EnableAmplitude": False,
            "AmplitudeValues": ["0, 0", "1, 1"],
        }
        values.update(props)
        return fem(
            "Fem::ConstraintBodyHeatSource",
            name,
            python=True,
            References=refs,
            Mode=mode,
            **values,
        )

    @staticmethod
    def solver(**props: Any) -> SimpleNamespace:
        return fem("Fem::SolverOmphys", "SolverOmphys", python=True, **props)

    fem = staticmethod(fem)


@pytest.fixture
def fc() -> type[Builders]:
    return Builders
