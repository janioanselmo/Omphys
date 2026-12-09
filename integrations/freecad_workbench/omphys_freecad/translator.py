"""Translate a FreeCAD FEM analysis into an Omphys model (heat transfer), ADR 0021.

The translator is duck-typed: it reads FEM objects by the attribute names
FreeCAD 26.3 gives them (``References``, ``Material``, ``ConstraintType``,
``DistributedHeatFlux``...), so it runs, and is tested, without FreeCAD.

Mapping (the table "Mapping FEM objects to the Omphys model" of ADR 0021):

=================================  ==========================================
FEM object                         Omphys model
=================================  ==========================================
analysis                           one model file, ``name`` from its label
mesh object (its ``Shape``)        ``geometry.source.mesh`` (``.msh``, mm)
``MaterialCommon``                 ``materials.<name>`` and region ``<name>``
``ConstraintTemperature``          ``{type: temperature}``
``ConstraintHeatflux`` Flux        ``{type: heat_flux}`` (same sign, see below)
``ConstraintHeatflux`` Convection  ``{type: convection}``
``ConstraintHeatflux`` Radiation   ``{type: radiation}``
``ConstraintInitialTemperature``   ``physics.heat.initial.temperature``
``ConstraintBodyHeatSource``       ``{type: heat_source, power_density}``
amplitude (``AmplitudeValues``)    a ``{table: {time, value}}`` (transient)
Omphys solver object               ``studies`` and ``discretization``
=================================  ==========================================

Every region and boundary is a Gmsh physical group named by
:func:`omphys_freecad.naming.group_name`; :attr:`Translation.groups` tells the
mesh writer which solids and faces go into each.

Sign of the heat flux (*to verify* with an analytic case run through FreeCAD,
ADR 0021 "Consequences"): FreeCAD gives the same ``DistributedHeatFlux`` to
CalculiX (``*DFLUX``) and to Elmer (``Heat Flux``), where a positive value is
heat entering the body. Omphys's ``heat_flux`` is also inward positive, so the
value is copied unchanged.

What Omphys cannot represent (concentrated heat flux, cavity radiation,
mechanical and electromagnetic constraints...) is reported in
:attr:`Translation.warnings` and left out, as Elmer's writer does; what makes
the model impossible (no mesh, no material, a solid without material...) is
reported in :attr:`Translation.errors`.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from omphys_freecad import __version__
from omphys_freecad.naming import group_name, identifier
from omphys_freecad.values import (
    PropertyValueError,
    amplitude_table,
    magnitude,
    quantity_text,
    split_quantity_text,
)

PHYSICS_LABEL = "heat"
"""Label of the heat transfer setup in the model file."""

STUDY_NAME = "main"
"""Name of the study in the model file."""

OUTPUT_FORMATS = ("xdmf", "vtk")
"""Field files written: VTK (``.pvd``) for FreeCAD's result pipeline, XDMF for ParaView."""

LENGTH_UNIT = "mm"
"""FreeCAD's length unit; the mesh file is written in it."""

ANALYSIS_TYPES = ("Stationary", "Transient")
"""Values of the solver object's ``AnalysisType``."""

TIME_SCHEMES = {"Backward Euler": "backward_euler", "Crank-Nicolson": "crank_nicolson"}
"""Values of the solver object's ``TimeScheme`` and the Omphys scheme of each."""

DEGREES = (1, 2, 3)
"""Element degrees Omphys offers for heat transfer (ADR 0017)."""

MATERIAL_PROPERTIES = {
    "ThermalConductivity": "thermal_conductivity",
    "Density": "density",
    "SpecificHeat": "heat_capacity",
}
"""FreeCAD material card keys and the Omphys property of each."""

# How many kg/m^3 one unit of density is, for the units FreeCAD material cards use.
_DENSITY_UNITS = {
    "kg/m^3": 1.0,
    "kg/m3": 1.0,
    "g/cm^3": 1e3,
    "g/cm3": 1e3,
    "kg/mm^3": 1e9,
    "g/mm^3": 1e6,
    "t/mm^3": 1e12,
}

_MATERIAL = "Fem::MaterialCommon"
_TEMPERATURE = "Fem::ConstraintTemperature"
_HEAT_FLUX = "Fem::ConstraintHeatflux"
_INITIAL = "Fem::ConstraintInitialTemperature"
_BODY_HEAT = "Fem::ConstraintBodyHeatSource"
# Members that are not part of the physics description: solvers and their
# equations, results and post-processing, mesh refinements, documents.
_IGNORED_PREFIXES = (
    "Fem::Solver",
    "Fem::Equation",
    "Fem::FemResult",
    "Fem::FemPost",
    "Fem::MeshResult",
    "Fem::MeshGroup",
    "Fem::MeshRegion",
    "Fem::MeshBoundaryLayer",
    "App::",
)

Reference = tuple[str, str]
"""A sub-element of a shape: (object ``Name``, element name such as ``Face3``)."""


@dataclass(frozen=True, slots=True)
class PhysicalGroup:
    """A Gmsh physical group the mesh file must contain.

    Parameters
    ----------
    name : str
        Group name; the same name is the region or boundary in the model.
    dimension : int
        3 for a region (solids), 2 for a boundary (faces).
    references : tuple of Reference
        The solids or faces in the group.
    remaining : bool, optional
        For a region: it also takes every solid of the meshed shape that no
        other region takes (a material without ``References``).
    """

    name: str
    dimension: int
    references: tuple[Reference, ...]
    remaining: bool = False


@dataclass(frozen=True, slots=True)
class Translation:
    """Result of :func:`translate`.

    Parameters
    ----------
    model : dict
        The Omphys model, ready for :func:`omphys_freecad.yamlio.dump_yaml`.
    groups : tuple of PhysicalGroup
        Regions first, then boundaries, for the mesh writer.
    warnings : tuple of str
        What was left out or changed; the model is still valid.
    errors : tuple of str
        What makes the model impossible; do not run it.
    """

    model: dict[str, Any]
    groups: tuple[PhysicalGroup, ...]
    warnings: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        """Whether the model can be written and run."""
        return not self.errors


def fem_type(obj: Any) -> str:
    """FEM type of an object, as ``femtools.femutils.type_of_obj`` reads it.

    Python objects carry it in ``Proxy.Type`` (``Fem::MaterialCommon``);
    C++ objects in ``TypeId`` (``Fem::ConstraintTemperature``).
    """
    proxy_type = getattr(getattr(obj, "Proxy", None), "Type", None)
    if isinstance(proxy_type, str):
        return proxy_type
    return str(getattr(obj, "TypeId", ""))


def references(obj: Any) -> list[Reference]:
    """Sub-elements an object applies to, from its ``References``.

    ``References`` is a list of ``(shape object, element names)`` pairs; the
    names may be a tuple, a list or a single string.
    """
    pairs: list[Reference] = []
    for owner, subs in getattr(obj, "References", None) or ():
        names = (subs,) if isinstance(subs, str) else tuple(subs)
        pairs.extend((str(owner.Name), str(sub)) for sub in names)
    return pairs


def _label(obj: Any) -> str:
    return str(getattr(obj, "Label", None) or getattr(obj, "Name", "?"))


@dataclass(slots=True)
class _Region:
    name: str
    material: Any
    solids: set[Reference]
    remaining: bool


@dataclass(slots=True)
class _Translator:
    members: Sequence[Any]
    solver: Any
    name: str
    mesh_file: str
    freecad_version: str
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    regions: list[_Region] = field(default_factory=list)
    boundary_groups: list[PhysicalGroup] = field(default_factory=list)
    shape_object: Any = None
    transient: bool = False

    # ------------------------------------------------------------------ entry

    def run(self) -> Translation:
        kinds = self.classify()
        self.transient = self.analysis_type() == "Transient"
        self.read_mesh(kinds["mesh"])
        materials = self.read_materials(kinds["material"])
        conditions: list[dict[str, Any]] = []
        for obj in kinds["temperature"]:
            conditions.extend(self.temperature(obj))
        for obj in kinds["heat_flux"]:
            conditions.extend(self.heat_flux(obj))
        self.warn_shared_faces()
        sources: list[dict[str, Any]] = []
        for obj in kinds["body_heat"]:
            sources.extend(self.body_heat_source(obj))
        physics: dict[str, Any] = {"type": "heat_transfer"}
        if conditions:
            physics["boundary_conditions"] = conditions
        if sources:
            physics["sources"] = sources
        initial = self.initial(kinds["initial"])
        if initial is not None:
            physics["initial"] = {"temperature": initial}
        degree = self.degree()
        if degree != 1:
            physics["discretization"] = {"degree": degree}
        model: dict[str, Any] = {
            "schema_version": 1,
            "name": identifier(self.name),
            "description": self.description(),
            "geometry": self.geometry(),
            "materials": materials,
            "physics": {PHYSICS_LABEL: physics},
            "studies": {STUDY_NAME: {"steps": [self.step()]}},
            "output": {"formats": list(OUTPUT_FORMATS)},
        }
        groups = tuple(
            PhysicalGroup(r.name, 3, tuple(sorted(r.solids)), r.remaining) for r in self.regions
        )
        return Translation(
            model, groups + tuple(self.boundary_groups), tuple(self.warnings), tuple(self.errors)
        )

    # ------------------------------------------------------------------ members

    def classify(self) -> dict[str, list[Any]]:
        kinds: dict[str, list[Any]] = {
            key: [] for key in ("mesh", "material", "temperature", "heat_flux", "initial")
        }
        kinds["body_heat"] = []
        exact = {
            _MATERIAL: "material",
            _TEMPERATURE: "temperature",
            _HEAT_FLUX: "heat_flux",
            _INITIAL: "initial",
            _BODY_HEAT: "body_heat",
        }
        for obj in self.members:
            if obj is self.solver or getattr(obj, "Suppressed", False):
                continue
            kind = fem_type(obj)
            if kind in exact:
                kinds[exact[kind]].append(obj)
            elif kind.startswith("Fem::FemMesh"):
                kinds["mesh"].append(obj)
            elif kind.startswith(_IGNORED_PREFIXES):
                continue
            elif kind.startswith(("Fem::Constraint", "Fem::Constant", "Fem::Material")):
                self.warnings.append(
                    f"{_label(obj)} ({kind}) is not supported by Omphys heat transfer; ignored."
                )
        return kinds

    def read_mesh(self, meshes: list[Any]) -> None:
        if len(meshes) != 1:
            self.errors.append(
                f"The analysis needs exactly one mesh object; it has {len(meshes)}."
            )
            return
        mesh = meshes[0]
        self.shape_object = getattr(mesh, "Shape", None)
        if self.shape_object is None:
            self.errors.append(f"Mesh {_label(mesh)} has no shape to mesh.")
        if str(getattr(mesh, "ElementOrder", "1st")) == "2nd":
            self.warnings.append(
                f"Mesh {_label(mesh)} asks for second-order elements; Omphys reads first-order "
                "meshes only, so the mesh is written first-order. Raise the solver's "
                "ElementDegree instead."
            )

    def solid_names(self) -> list[Reference] | None:
        shape = getattr(self.shape_object, "Shape", None)
        solids = getattr(shape, "Solids", None)
        if self.shape_object is None or solids is None:
            return None
        owner = str(self.shape_object.Name)
        return [(owner, f"Solid{i}") for i in range(1, len(solids) + 1)]

    # ------------------------------------------------------------------ materials

    def read_materials(self, materials: list[Any]) -> dict[str, Any]:
        if not materials:
            self.errors.append("The analysis needs at least one material.")
        documents: dict[str, Any] = {}
        claimed: dict[Reference, str] = {}
        unreferenced = []
        for material in materials:
            name = group_name(material)
            refs = references(material)
            solids = {ref for ref in refs if ref[1].startswith("Solid")}
            if len(solids) != len(refs):
                self.warnings.append(
                    f"Material {_label(material)}: only solids are supported (3D analyses); "
                    "its other references are ignored."
                )
            if refs and not solids:
                self.errors.append(f"Material {_label(material)} references no solid.")
            for ref in sorted(solids):
                if ref in claimed:
                    self.errors.append(
                        f"{ref[0]}.{ref[1]} has two materials: {claimed[ref]} and {name}."
                    )
                claimed[ref] = name
            if not refs:
                unreferenced.append(material)
            self.regions.append(_Region(name, material, solids, remaining=not refs))
            documents[name] = self.material_document(material, name)
        if len(unreferenced) > 1:
            self.errors.append(
                "Only one material may leave its References empty (it takes the remaining "
                "solids); these do: " + ", ".join(_label(m) for m in unreferenced) + "."
            )
        all_solids = self.solid_names()
        if all_solids is not None:
            free = [ref for ref in all_solids if ref not in claimed]
            for region in self.regions:
                if region.remaining:
                    region.solids = set(free)
            if free and not unreferenced and materials:
                self.errors.append(
                    "These solids have no material: "
                    + ", ".join(f"{owner}.{sub}" for owner, sub in free)
                    + "."
                )
        return documents

    def material_document(self, material: Any, name: str) -> dict[str, Any]:
        card = dict(getattr(material, "Material", None) or {})
        properties: dict[str, str] = {}
        for key, omphys_key in MATERIAL_PROPERTIES.items():
            if key in card and str(card[key]).strip():
                properties[omphys_key] = str(card[key]).strip()
        if "thermal_conductivity" not in properties:
            self.errors.append(f"Material {_label(material)} has no ThermalConductivity.")
        if self.transient:
            for key, omphys_key in MATERIAL_PROPERTIES.items():
                if omphys_key != "thermal_conductivity" and omphys_key not in properties:
                    self.errors.append(
                        f"Material {_label(material)} has no {key}; a transient analysis needs it."
                    )
        document: dict[str, Any] = {"regions": [name]}
        display = str(card.get("Name") or _label(material))
        if display != name:
            document["name"] = display
        document["properties"] = properties
        return document

    # ------------------------------------------------------------------ boundaries

    def boundary(self, obj: Any) -> str | None:
        """Register the faces of a constraint as a boundary; return its name."""
        refs = references(obj)
        faces = tuple(ref for ref in refs if ref[1].startswith("Face"))
        if len(faces) != len(refs):
            self.warnings.append(
                f"{_label(obj)}: only faces are supported as boundaries; its other "
                "references are ignored."
            )
        if not faces:
            self.warnings.append(f"{_label(obj)} references no face; ignored.")
            return None
        name = group_name(obj)
        self.boundary_groups.append(PhysicalGroup(name, 2, faces))
        return name

    def warn_shared_faces(self) -> None:
        owners: dict[Reference, list[str]] = {}
        for group in self.boundary_groups:
            for ref in group.references:
                owners.setdefault(ref, []).append(group.name)
        for ref, names in sorted(owners.items()):
            if len(names) > 1:
                self.warnings.append(
                    f"{ref[0]}.{ref[1]} is in several constraints ({', '.join(names)}); "
                    "Omphys may refuse a face in two boundaries."
                )

    def value(self, obj: Any, prop: str, unit: str, factor: float = 1.0) -> float | None:
        try:
            return magnitude(getattr(obj, prop), unit, factor)
        except AttributeError:
            self.errors.append(f"{_label(obj)} has no property {prop}.")
        except PropertyValueError as error:
            self.errors.append(f"{_label(obj)}.{prop}: {error}.")
        return None

    def varying(self, obj: Any, value: float, unit: str) -> str | dict[str, Any]:
        """Return the value, times the object's amplitude in a transient analysis."""
        if not getattr(obj, "EnableAmplitude", False):
            return quantity_text(value, unit)
        if not self.transient:
            self.warnings.append(
                f"{_label(obj)}: the amplitude is ignored in a stationary analysis."
            )
            return quantity_text(value, unit)
        try:
            rows = amplitude_table(list(getattr(obj, "AmplitudeValues", ())))
        except PropertyValueError as error:
            self.errors.append(f"{_label(obj)}.AmplitudeValues: {error}.")
            return quantity_text(value, unit)
        return {
            "table": {
                "time": [quantity_text(time, "s") for time, _ in rows],
                "value": [quantity_text(value * factor, unit) for _, factor in rows],
            }
        }

    def no_amplitude(self, obj: Any) -> None:
        if getattr(obj, "EnableAmplitude", False):
            self.warnings.append(
                f"{_label(obj)}: amplitudes are supported for heat flux only; ignored."
            )

    def temperature(self, obj: Any) -> list[dict[str, Any]]:
        kind = str(getattr(obj, "ConstraintType", "Temperature"))
        if kind != "Temperature":
            self.warnings.append(
                f"{_label(obj)}: a concentrated heat flux (W) has no Omphys equivalent; ignored."
            )
            return []
        name = self.boundary(obj)
        value = self.value(obj, "Temperature", "K")
        if name is None or value is None:
            return []
        return [
            {
                "type": "temperature",
                "boundaries": [name],
                "temperature": self.varying(obj, value, "K"),
            }
        ]

    def heat_flux(self, obj: Any) -> list[dict[str, Any]]:
        kind = str(getattr(obj, "ConstraintType", "Flux"))
        if kind == "DFlux":  # FreeCAD 1.x's name; 26.3 calls it Flux (DistributedHeatFlux)
            kind = "Flux"
        if kind == "Radiation" and getattr(obj, "CavityRadiation", False):
            self.warnings.append(
                f"{_label(obj)}: cavity (surface-to-surface) radiation is not supported; ignored."
            )
            return []
        if kind not in {"Flux", "Convection", "Radiation"}:
            self.warnings.append(f"{_label(obj)}: heat flux type {kind!r} unknown; ignored.")
            return []
        name = self.boundary(obj)
        if name is None:
            return []
        condition: dict[str, Any] = {"type": "", "boundaries": [name]}
        if kind == "Flux":
            prop = "DistributedHeatFlux" if hasattr(obj, "DistributedHeatFlux") else "DFlux"
            flux = self.value(obj, prop, "W/m^2")
            if flux is None:
                return []
            # Same sign: FreeCAD and Omphys both count heat entering the body as positive.
            condition.update(type="heat_flux", heat_flux=self.varying(obj, flux, "W/m^2"))
        elif kind == "Convection":
            self.no_amplitude(obj)
            film = self.value(obj, "FilmCoef", "W/(m^2*K)")
            ambient = self.value(obj, "AmbientTemp", "K")
            if film is None or ambient is None:
                return []
            condition.update(
                type="convection",
                heat_transfer_coefficient=quantity_text(film, "W/(m^2*K)"),
                external_temperature=quantity_text(ambient, "K"),
            )
        else:
            self.no_amplitude(obj)
            emissivity = self.value(obj, "Emissivity", "")
            ambient = self.value(obj, "AmbientTemp", "K")
            if emissivity is None or ambient is None:
                return []
            condition.update(
                type="radiation",
                emissivity=emissivity,
                ambient_temperature=quantity_text(ambient, "K"),
            )
        return [condition]

    # ------------------------------------------------------------------ volume

    def initial(self, objects: list[Any]) -> str | None:
        if not objects:
            if self.transient:
                self.errors.append(
                    "A transient analysis needs an initial temperature "
                    "(ConstraintInitialTemperature)."
                )
            return None
        obj = objects[0]
        if len(objects) > 1:
            self.warnings.append(
                "Several initial temperatures; Omphys takes one for the whole model: "
                f"{_label(obj)}."
            )
        if references(obj):
            self.warnings.append(
                f"{_label(obj)}: an initial temperature per region is not supported; it applies "
                "to the whole model."
            )
        if getattr(obj, "EnableFinalTemperature", False):
            self.warnings.append(f"{_label(obj)}: the final temperature is ignored.")
        value = self.value(obj, "InitialTemperature", "K")
        return None if value is None else quantity_text(value, "K")

    def regions_of(self, obj: Any) -> list[_Region] | None:
        """Regions a body heat source covers; ``None`` if it cuts through one."""
        solids = {ref for ref in references(obj) if ref[1].startswith("Solid")}
        if not solids:
            return list(self.regions)
        covered = [r for r in self.regions if r.solids and r.solids <= solids]
        if set().union(*(r.solids for r in covered)) != solids:
            self.errors.append(
                f"{_label(obj)}: a body heat source must cover whole materials (every solid "
                "of each material it touches) in this version."
            )
            return None
        return covered

    def density(self, region: _Region) -> tuple[float, str] | None:
        """Density of a region's material as (number, unit)."""
        card = dict(getattr(region.material, "Material", None) or {})
        text = str(card.get("Density", "")).strip()
        if not text:
            self.errors.append(
                f"Material {_label(region.material)} has no Density; a body heat source "
                "given as a dissipation rate (W/kg) needs it."
            )
            return None
        try:
            number, unit = split_quantity_text(text)
        except PropertyValueError as error:
            self.errors.append(f"Material {_label(region.material)}.Density: {error}.")
            return None
        compact = unit.replace(" ", "").replace("**", "^")
        if compact in _DENSITY_UNITS:
            return number * _DENSITY_UNITS[compact], "kg/m^3"
        return number, f"({unit})"

    def volume(self, obj: Any, regions: list[_Region]) -> float | None:
        """Volume in mm^3 of the solids of ``regions``, or of the whole shape."""
        try:
            if references(obj):
                return sum(self.solid_volume(ref) for region in regions for ref in region.solids)
            return float(self.shape_object.Shape.Volume)
        except (AttributeError, LookupError, TypeError, ValueError) as error:
            self.errors.append(f"{_label(obj)}: cannot measure the volume ({error}).")
            return None

    def solid_volume(self, ref: Reference) -> float:
        owner = self.find_object(ref[0])
        if hasattr(owner, "getSubObject"):
            return float(owner.getSubObject(ref[1]).Volume)
        return float(owner.Shape.getElement(ref[1]).Volume)

    def find_object(self, name: str) -> Any:
        candidates = [self.shape_object]
        for region in self.regions:
            pairs = getattr(region.material, "References", None) or ()
            candidates.extend(owner for owner, _ in pairs)
        for candidate in candidates:
            if candidate is not None and str(candidate.Name) == name:
                return candidate
        raise LookupError(name)

    def body_heat_source(self, obj: Any) -> list[dict[str, Any]]:
        self_regions = self.regions_of(obj)
        if self_regions is None:
            return []
        everywhere = not references(obj)
        mode = str(getattr(obj, "Mode", "Dissipation Rate"))
        if mode == "Total Power":
            power = self.value(obj, "TotalPower", "W", 1e-6)
            volume = self.volume(obj, self_regions)
            if power is None or volume is None:
                return []
            if volume <= 0:
                self.errors.append(f"{_label(obj)}: the volume is zero.")
                return []
            # W/mm^3 -> W/m^3
            density = power / volume * 1e9
            source: dict[str, Any] = {"type": "heat_source"}
            if not everywhere:
                source["regions"] = [r.name for r in self_regions]
            source["power_density"] = self.varying(obj, density, "W/m^3")
            return [source]
        if mode != "Dissipation Rate":
            self.warnings.append(f"{_label(obj)}: mode {mode!r} unknown; ignored.")
            return []
        rate = self.value(obj, "DissipationRate", "W/kg", 1e-6)
        if rate is None:
            return []
        sources = []
        # One source per material: power density = rate x density of that material.
        for region in self_regions:
            rho = self.density(region)
            if rho is None:
                continue
            number, unit = rho
            unit_text = "W/m^3" if unit == "kg/m^3" else f"W/kg*{unit}"
            sources.append(
                {
                    "type": "heat_source",
                    "regions": [region.name],
                    "power_density": self.varying(obj, rate * number, unit_text),
                }
            )
        return sources

    # ------------------------------------------------------------------ solver object

    def analysis_type(self) -> str:
        kind = str(getattr(self.solver, "AnalysisType", "Stationary"))
        if kind not in ANALYSIS_TYPES:
            self.errors.append(f"Solver AnalysisType {kind!r} is not one of {ANALYSIS_TYPES}.")
        return kind

    def degree(self) -> int:
        # An enumeration property in FreeCAD, so it reads as text ("2").
        degree = getattr(self.solver, "ElementDegree", 1)
        number = int(degree) if str(degree).isdigit() else None
        if number not in DEGREES:
            self.errors.append(f"Solver ElementDegree {degree!r} is not one of {DEGREES}.")
            return 1
        return int(degree)

    def step(self) -> dict[str, Any]:
        if not self.transient:
            return {"type": "stationary"}
        end = self.value(self.solver, "EndTime", "s")
        step = self.value(self.solver, "TimeStep", "s")
        scheme_name = str(getattr(self.solver, "TimeScheme", "Backward Euler"))
        if scheme_name not in TIME_SCHEMES:
            self.errors.append(
                f"Solver TimeScheme {scheme_name!r} is not one of {tuple(TIME_SCHEMES)}."
            )
        if end is not None and step is not None and not 0 < step <= end:
            self.errors.append("Solver: need 0 < TimeStep <= EndTime.")
        transient: dict[str, Any] = {
            "type": "transient",
            "span": {
                "start": "0 s",
                "end": quantity_text(end or 0.0, "s"),
                "step": quantity_text(step or 0.0, "s"),
            },
            "scheme": TIME_SCHEMES.get(scheme_name, "backward_euler"),
        }
        output_every = int(getattr(self.solver, "OutputEvery", 1) or 1)
        if output_every != 1:
            transient["output_every"] = output_every
        return transient

    # ------------------------------------------------------------------ geometry

    def geometry(self) -> dict[str, Any]:
        regions = [r.name for r in self.regions]
        boundaries = [g.name for g in self.boundary_groups]
        source: dict[str, Any] = {
            "mesh": self.mesh_file,
            "unit": LENGTH_UNIT,
            "regions": {name: name for name in regions},
        }
        if boundaries:
            source["boundaries"] = {name: name for name in boundaries}
        geometry: dict[str, Any] = {"space": "3d", "regions": regions}
        if boundaries:
            geometry["boundaries"] = boundaries
        geometry["source"] = source
        return geometry

    def description(self) -> str:
        text = f"Written by the Omphys FreeCAD add-on {__version__}"
        if self.freecad_version:
            text += f" (FreeCAD {self.freecad_version})"
        return f"{text} from analysis {self.name!r}."


def translate(
    members: Iterable[Any],
    solver: Any,
    *,
    name: str = "freecad_analysis",
    mesh_file: str = "mesh.msh",
    freecad_version: str = "",
) -> Translation:
    """Translate the members of a FEM analysis into an Omphys heat transfer model.

    Parameters
    ----------
    members : iterable
        The analysis members (``analysis.Group``): mesh, materials, constraints;
        solvers, results and unknown objects are skipped.
    solver : Any
        The Omphys solver object, with ``AnalysisType``, ``EndTime``,
        ``TimeStep``, ``TimeScheme``, ``OutputEvery`` and ``ElementDegree``;
        missing properties take their defaults (stationary, degree 1).
    name : str, optional
        The analysis label; becomes the model ``name`` (made a valid name).
    mesh_file : str, optional
        The mesh file, relative to the model file.
    freecad_version : str, optional
        Recorded in the model description.

    Returns
    -------
    Translation
        The model, the physical groups of the mesh, warnings and errors.
    """
    return _Translator(list(members), solver, name, mesh_file, freecad_version).run()


__all__ = [
    "ANALYSIS_TYPES",
    "DEGREES",
    "OUTPUT_FORMATS",
    "TIME_SCHEMES",
    "PhysicalGroup",
    "Translation",
    "fem_type",
    "references",
    "translate",
]
