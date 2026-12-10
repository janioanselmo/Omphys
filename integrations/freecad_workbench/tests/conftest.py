"""Fake FreeCAD FEM objects: the attributes the translator reads, nothing more.

Each fake carries the property names of FreeCAD 26.3 (``References``,
``ConstraintType``, ``DistributedHeatFlux``...). ``Quantity.getValueAs`` only
answers in the unit the quantity was made with, so a test fails if the
translator asks for a different unit than the one FreeCAD documents.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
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


class Shape:
    """A Part shape: solids, volume, and ``exportBrep`` (copies ``brep`` or writes a marker)."""

    def __init__(self, count: int, volume: float, brep: Path | None = None) -> None:
        self.Solids = [object()] * count
        self.Volume = volume
        self.brep = brep
        self.Placement: Any = None
        self.exported: list[str] = []

    def copy(self) -> Shape:
        twin = Shape(len(self.Solids), self.Volume, self.brep)
        twin.exported = self.exported
        return twin

    def exportBrep(self, path: str) -> None:  # noqa: N802 - FreeCAD's name
        self.exported.append(path)
        content = self.brep.read_bytes() if self.brep else b"fake BREP\n"
        Path(path).write_bytes(content)


class Part:
    """A Part feature with ``count`` solids of ``solid_volume`` mm^3 each.

    Its faces have ``face_area`` mm^2 each, or the area ``areas`` gives by name.
    """

    def __init__(
        self,
        name: str = "Box",
        count: int = 1,
        solid_volume: float = 1000.0,
        brep: Path | None = None,
        face_area: float = 100.0,
        areas: dict[str, float] | None = None,
    ) -> None:
        self.Name = name
        self.Label = name
        self.TypeId = "Part::Feature"
        self.Shape = Shape(count, count * solid_volume, brep)
        self._solid_volume = solid_volume
        self._face_area = face_area
        self._areas = areas or {}

    def getSubObject(self, sub: str) -> SimpleNamespace:  # noqa: N802 - FreeCAD's name
        if sub.startswith("Face"):
            return SimpleNamespace(Area=self._areas.get(sub, self._face_area))
        assert sub.startswith("Solid")
        return SimpleNamespace(Volume=self._solid_volume)


@dataclass
class Vector:
    """A FreeCAD ``Vector``."""

    x: float
    y: float
    z: float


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
    Vector = Vector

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
    def fixed(name: str, refs: list[Any]) -> Any:
        return fem("Fem::ConstraintFixed", name, References=refs)

    @staticmethod
    def displacement(name: str, refs: list[Any], **components: Any) -> Any:
        """``ConstraintDisplacement``; ``x=0.5`` fixes x at 0.5 mm, the others stay free."""
        values: dict[str, Any] = {"useFlowSurfaceForce": False, "EnableAmplitude": False}
        for axis in "xyz":
            values[f"{axis}Free"] = axis not in components
            values[f"{axis}Displacement"] = Quantity(components.pop(axis, 0.0) * 1e-3, "m")
            values[f"has{axis.upper()}Formula"] = False
            values[f"{axis}DisplacementFormula"] = ""
            values[f"rot{axis}Free"] = True
        values.update(components)
        return fem("Fem::ConstraintDisplacement", name, References=refs, **values)

    @staticmethod
    def force(
        name: str, refs: list[Any], newton: float, direction: tuple[float, float, float]
    ) -> Any:
        return fem(
            "Fem::ConstraintForce",
            name,
            References=refs,
            Force=Quantity(newton, "N"),
            DirectionVector=Vector(*direction),
            Reversed=False,
            EnableAmplitude=False,
        )

    @staticmethod
    def pressure(name: str, refs: list[Any], pascal: float, reversed_: bool = False) -> Any:
        return fem(
            "Fem::ConstraintPressure",
            name,
            References=refs,
            Pressure=Quantity(pascal, "Pa"),
            Reversed=reversed_,
            EnableAmplitude=False,
        )

    @staticmethod
    def self_weight(
        gravity: float = 9.80665, direction: tuple[float, float, float] = (0.0, 0.0, -1.0)
    ) -> Any:
        return fem(
            "Fem::ConstraintSelfWeight",
            "ConstraintSelfWeight",
            python=True,
            References=[],
            GravityAcceleration=Quantity(gravity, "m/s^2"),
            GravityDirection=Vector(*direction),
        )

    @staticmethod
    def potential(name: str, refs: list[Any], volt: float, **props: Any) -> Any:
        """``ConstraintElectrostaticPotential`` (1.x; 26.3: ``ConstraintElectromagnetic``)."""
        type_id = props.pop("type_id", "Fem::ConstraintElectrostaticPotential")
        values: dict[str, Any] = {
            "Potential": Quantity(volt, "V"),
            "PotentialEnabled": True,
            "BoundaryCondition": "Dirichlet",
            "ElectricFluxDensity": Quantity(0.0, "C/m^2"),
            "PotentialConstant": False,
            "CapacitanceBodyEnabled": False,
            "ElectricForcecalculation": False,
            "EnableAV": False,
        }
        values.update(props)
        return fem(type_id, name, python=True, References=refs, **values)

    @staticmethod
    def current_density(name: str, refs: list[Any], density: float, mode: str = "Normal") -> Any:
        return fem(
            "Fem::ConstraintCurrentDensity",
            name,
            python=True,
            References=refs,
            Mode=mode,
            NormalCurrentDensity_re=Quantity(density, "A/m^2"),
            NormalCurrentDensity_im=Quantity(0.0, "A/m^2"),
        )

    @staticmethod
    def solver(**props: Any) -> SimpleNamespace:
        return fem("Fem::SolverOmphys", "SolverOmphys", python=True, **props)

    fem = staticmethod(fem)


@pytest.fixture
def fc() -> type[Builders]:
    return Builders
