"""Translate a FreeCAD FEM analysis into an Omphys model, ADR 0021.

The translator is duck-typed: it reads FEM objects by the attribute names
FreeCAD gives them (``References``, ``Material``, ``ConstraintType``,
``DistributedHeatFlux``...), so it runs, and is tested, without FreeCAD.

It writes up to three physics, chosen by the constraints in the analysis
(or by the solver's ``Physics`` property), and couples them when two meet
(the solver's ``Coupling`` property):

=================================  ==========================================
FEM object                         Omphys model
=================================  ==========================================
analysis                           one model file, ``name`` from its label
mesh object (its ``Shape``)        ``geometry.source.mesh`` (``.msh``, mm)
``MaterialCommon``                 ``materials.<name>`` and region ``<name>``
**heat** (``heat_transfer``)
``ConstraintTemperature``          ``{type: temperature}``
``ConstraintHeatflux`` Flux        ``{type: heat_flux}`` (same sign, see below)
``ConstraintHeatflux`` Convection  ``{type: convection}``
``ConstraintHeatflux`` Radiation   ``{type: radiation}``
``ConstraintInitialTemperature``   ``physics.heat.initial.temperature``
``ConstraintBodyHeatSource``       ``{type: heat_source, power_density}``
**solid** (``solid_mechanics``)
``ConstraintFixed``                ``{type: fixed}``
``ConstraintDisplacement``         ``{type: prescribed_displacement}``, by component
``ConstraintForce``                ``{type: traction}``, force / area of the faces
``ConstraintPressure``             ``{type: pressure}`` (same sign; ``Reversed`` flips)
``ConstraintSelfWeight``           ``{type: gravity}`` source
**heat and solid**
amplitude (``AmplitudeValues``)    a ``{table: {time, value}}`` (transient)
**electric** (``electric_currents``)
``ConstraintElectrostaticPotential``  ``{type: electric_potential}``
``ConstraintCurrentDensity`` Normal   ``{type: normal_current_density}``
**couplings**
heat + solid                       ``thermal_expansion`` (reference: initial temperature)
heat + electric                    ``joule_heating``
**Omphys objects** (ADR 0039)
*Omphys physics* ``bioheat``       the heat physics becomes ``bioheat`` (Pennes)
*Omphys physics* ``pde``           one ``pde`` physics (coefficient or general form)
*Omphys boundary condition*        ``dirichlet`` or ``flux`` of a ``pde``
Omphys solver object               ``studies`` and ``discretization``
solver ``ExtraYaml``               merged over the model (:mod:`.extra_yaml`)
=================================  ==========================================

The *Omphys physics* objects carry the settings their module declares
(:mod:`omphys_freecad.catalog`). A ``bioheat`` object turns the heat transfer
of the analysis into Pennes bioheat: every thermal constraint applies to it,
the blood and tissue values come from the object (a material card key of the
same name overrides a tissue value), and the couplings take it as their heat
physics.

Every region and boundary is a Gmsh physical group named by
:func:`omphys_freecad.naming.group_name`; :attr:`Translation.groups` tells the
mesh writer which solids and faces go into each.

Signs. FreeCAD gives the same ``DistributedHeatFlux`` to CalculiX (``*DFLUX``)
and Elmer (``Heat Flux``), where a positive value is heat entering the body;
Omphys's ``heat_flux`` is also inward positive, so the value is copied
unchanged (verified by an analytic case). A positive FreeCAD ``Pressure``
pushes on the face (CalculiX ``*DLOAD P``; Elmer writes ``-p`` as its
outward ``Normal Force``), as Omphys's ``pressure`` does; ``Reversed`` flips
it. A ``Force`` is the total force on all its faces (CalculiX spreads it by
area), so the traction is the force over their total area, along
``DirectionVector`` (which already holds ``Reversed``).

What Omphys cannot represent (concentrated heat flux, cavity radiation, forces
on edges, contact, electrostatics...) is reported in
:attr:`Translation.warnings` and left out, as Elmer's writer does; what makes
the model impossible (no mesh, no material, a solid without material...) is
reported in :attr:`Translation.errors`.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from omphys_freecad import __version__, catalog, extra_yaml
from omphys_freecad.naming import group_name, identifier
from omphys_freecad.objects import BOUNDARY_KINDS, BOUNDARY_TYPE, PHYSICS_TYPE
from omphys_freecad.values import (
    PropertyValueError,
    amplitude_table,
    magnitude,
    quantity_text,
    setting_value,
    split_quantity_text,
)

PHYSICS_LABEL = "heat"
"""Label of the heat transfer setup in the model file."""

PHYSICS_LABELS = {"heat": "heat", "solid": "solid", "electric": "electric"}
"""Label in the model file of each physics the add-on writes."""

PHYSICS_TYPES = {
    "heat": "heat_transfer",
    "solid": "solid_mechanics",
    "electric": "electric_currents",
}
"""Omphys physics type of each physics the add-on writes."""

PHYSICS_CHOICES = ("auto", "heat", "solid", "electric")
"""Values of the solver object's ``Physics``: ``auto`` takes the physics of the constraints."""

COUPLING_CHOICES = ("auto", "none")
"""Values of the solver object's ``Coupling``: ``auto`` couples the physics that meet."""

COUPLING_STRATEGIES = ("segregated", "monolithic")
"""Values of the solver object's ``CouplingStrategy`` (ADR 0018)."""

STUDY_NAME = "main"
"""Name of the study in the model file."""

OUTPUT_FORMATS = ("xdmf", "vtk")
"""Field files written: VTK (``.pvd``) for FreeCAD's result pipeline, XDMF for ParaView."""

LENGTH_UNIT = "mm"
"""FreeCAD's length unit; the mesh file is written in it."""

ANALYSIS_TYPES = ("Stationary", "Transient", "Eigenfrequency")
"""Values of the solver object's ``AnalysisType``; eigenfrequency is for the solid only."""

TIME_SCHEMES = {"Backward Euler": "backward_euler", "Crank-Nicolson": "crank_nicolson"}
"""Values of the solver object's ``TimeScheme`` and the Omphys scheme of each."""

MODEL_SCHEMA_VERSION = 2
"""The version of the model files written: Omphys 2.0 and later read it (ADR 0091)."""

DEGREES = (1, 2, 3)
"""Element degrees Omphys offers for heat transfer and electric currents (ADR 0017)."""

SOLID_DEGREES = (1, 2)
"""Element degrees Omphys offers for solid mechanics."""

INCOMPRESSIBLE_MODEL = "incompressible_neo_hookean"
"""The solid's ``material_model`` that is solved in the mixed formulation only (ADR 0037)."""

MATERIAL_PROPERTIES = {
    "ThermalConductivity": "thermal_conductivity",
    "Density": "density",
    "SpecificHeat": "heat_capacity",
}
"""FreeCAD material card keys of heat transfer and the Omphys property of each."""

SOLID_PROPERTIES = {
    "YoungsModulus": "youngs_modulus",
    "PoissonRatio": "poissons_ratio",
    "Density": "density",
}
"""FreeCAD material card keys of solid mechanics and the Omphys property of each."""

ELECTRIC_PROPERTIES = {"ElectricalConductivity": "electrical_conductivity"}
"""FreeCAD material card key of electric currents and the Omphys property."""

EXPANSION_PROPERTIES = {"ThermalExpansionCoefficient": "thermal_expansion_coefficient"}
"""FreeCAD material card key of thermal expansion and the Omphys property."""

COUPLING_NAMES = {"thermal_expansion": "expansion", "joule_heating": "joule"}
"""Name in the model file of each coupling the add-on writes."""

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
_INITIAL = "Fem::ConstraintInitialTemperature"
# FEM type -> (kind, physics). The initial temperature belongs to heat but does
# not, alone, make an analysis thermal.
_KINDS: dict[str, tuple[str, str | None]] = {
    _MATERIAL: ("material", None),
    _INITIAL: ("initial", None),
    PHYSICS_TYPE: ("omphys_physics", None),
    BOUNDARY_TYPE: ("omphys_boundary", None),
    "Fem::ConstraintTemperature": ("temperature", "heat"),
    "Fem::ConstraintHeatflux": ("heat_flux", "heat"),
    "Fem::ConstraintBodyHeatSource": ("body_heat", "heat"),
    "Fem::ConstraintFixed": ("fixed", "solid"),
    "Fem::ConstraintDisplacement": ("displacement", "solid"),
    "Fem::ConstraintForce": ("force", "solid"),
    "Fem::ConstraintPressure": ("pressure", "solid"),
    "Fem::ConstraintSelfWeight": ("self_weight", "solid"),
    # FreeCAD 1.x; 26.3 calls the same object ConstraintElectromagnetic.
    "Fem::ConstraintElectrostaticPotential": ("potential", "electric"),
    "Fem::ConstraintElectromagnetic": ("potential", "electric"),
    "Fem::ConstraintCurrentDensity": ("current_density", "electric"),
}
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
_AXES = ("x", "y", "z")
# Electric potential options with no Omphys equivalent (FreeCAD 1.x and 26.3 names).
_POTENTIAL_OPTIONS = (
    "ElectricInfinity",
    "FarField",
    "PotentialConstant",
    "CapacitanceBodyEnabled",
    "ElectricForcecalculation",
    "EnableAV",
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
    physics : tuple of str
        The labels of the physics written (``heat``, ``solid``, ``electric``,
        ``bioheat``, a ``pde``'s label), in order.
    couplings : tuple of str
        The couplings written (``thermal_expansion``, ``joule_heating``).
    types : tuple of (str, str)
        ``(label, Omphys physics type)`` of each physics, when not the default.
    modules : tuple of (str, str)
        ``(module, physics type)`` of the module physics the model uses
        (``("bio", "bioheat")``): the engine must have them (*Check* asks it).
    extra : tuple of str
        The model keys the solver's ``ExtraYaml`` set or removed.
    """

    model: dict[str, Any]
    groups: tuple[PhysicalGroup, ...]
    warnings: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()
    physics: tuple[str, ...] = ("heat",)
    couplings: tuple[str, ...] = ()
    types: tuple[tuple[str, str], ...] = ()
    modules: tuple[tuple[str, str], ...] = ()
    extra: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        """Whether the model can be written and run."""
        return not self.errors

    def describe(self) -> str:
        """One line for the task panel: the physics and couplings written."""
        types = {**PHYSICS_TYPES, **dict(self.types)}
        text = "Omphys physics: " + (
            ", ".join(f"{name} ({types.get(name, '?')})" for name in self.physics) or "none"
        )
        if self.couplings:
            text += "; couplings: " + ", ".join(self.couplings)
        if self.extra:
            text += "; ExtraYaml: " + ", ".join(self.extra)
        return text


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


def _vector(value: Any) -> tuple[float, float, float] | None:
    """Read a FreeCAD ``Vector`` (``x``, ``y``, ``z``) or a sequence of three numbers."""
    try:
        if hasattr(value, "x"):
            return float(value.x), float(value.y), float(value.z)
        x, y, z = (float(item) for item in value)
    except (TypeError, ValueError):
        return None
    return x, y, z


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
    eigen: bool = False
    active: tuple[str, ...] = ("heat",)
    couplings: tuple[str, ...] = ()
    needs_density: list[str] = field(default_factory=list)
    labels: dict[str, str] = field(default_factory=lambda: dict(PHYSICS_LABELS))
    bioheat: Any = None
    bioheat_regions: set[str] | None = None
    pdes: list[Any] = field(default_factory=list)
    needs_sar_density: bool = False
    solid_options: dict[str, str] = field(default_factory=dict)

    # ------------------------------------------------------------------ entry

    def run(self) -> Translation:
        kinds = self.classify()
        kind = self.analysis_type()
        self.transient = kind == "Transient"
        self.eigen = kind == "Eigenfrequency"
        self.read_omphys_physics(kinds["omphys_physics"])
        self.active = self.choose_physics(kinds)
        if self.bioheat is not None and "heat" not in self.active:
            self.bioheat = None
        if self.bioheat is not None:
            self.labels["heat"] = "bioheat"
        self.couplings = self.choose_couplings()
        self.read_mesh(kinds["mesh"])
        self.assign_regions(kinds["material"])
        builders = {
            "heat": self.heat_physics,
            "solid": self.solid_physics,
            "electric": self.electric_physics,
        }
        physics: dict[str, Any] = {}
        for name in self.active:
            physics[self.labels[name]] = builders[name](kinds)
        physics.update(self.pde_documents(kinds["omphys_boundary"]))
        initial = kinds["initial"]
        if "heat" not in self.active and initial:
            self.warnings.append(
                f"{_label(initial[0])}: an initial temperature needs heat transfer in the "
                "analysis (a thermal constraint); ignored."
            )
        self.warn_shared_faces()
        # Material documents last: what they need depends on the constraints (gravity...).
        materials = {
            region.name: self.material_document(region.material, region.name)
            for region in self.regions
            if region.material is not None
        }
        degree = self.degree()
        for document in physics.values():
            # 1 is the degree of every physics here but the solid, which has 2 by itself.
            if degree != 1 or str(document.get("type", "")).startswith("solid_mechanics"):
                document["discretization"] = {"degree": degree}
        study: dict[str, Any] = {"steps": [self.step()]}
        model: dict[str, Any] = {
            "schema_version": MODEL_SCHEMA_VERSION,
            "name": identifier(self.name),
            "description": self.description(),
            "geometry": self.geometry(),
        }
        if materials:
            model["materials"] = materials
        model["physics"] = physics
        couplings = self.coupling_documents(kinds["initial"])
        if couplings:
            model["couplings"] = couplings
            study["coupling_strategy"] = self.coupling_strategy()
        model["studies"] = {STUDY_NAME: study}
        model["output"] = {"formats": list(OUTPUT_FORMATS)}
        extra = self.merge_extra(model)
        self.check_extra_degree(model)
        self.check_solid_formulation(model)
        groups = tuple(
            PhysicalGroup(r.name, 3, tuple(sorted(r.solids)), r.remaining) for r in self.regions
        )
        types = tuple(
            (label, str(document.get("type", "?")))
            for label, document in dict(model.get("physics") or {}).items()
            if isinstance(document, dict)
        )
        offered = catalog.physics_types()
        modules = tuple(
            dict.fromkeys((catalog.module_of(kind), kind) for _, kind in types if kind in offered)
        )
        return Translation(
            model,
            groups + tuple(self.boundary_groups),
            tuple(self.warnings),
            tuple(self.errors),
            tuple(label for label, _ in types),
            self.couplings,
            types,
            modules,
            tuple(extra),
        )

    # ------------------------------------------------------------------ members

    def classify(self) -> dict[str, list[Any]]:
        kinds: dict[str, list[Any]] = {"mesh": []}
        for kind, _ in _KINDS.values():
            kinds[kind] = []
        for obj in self.members:
            if obj is self.solver or getattr(obj, "Suppressed", False):
                continue
            kind = fem_type(obj)
            if kind in _KINDS:
                kinds[_KINDS[kind][0]].append(obj)
            elif kind.startswith("Fem::FemMesh"):
                kinds["mesh"].append(obj)
            elif kind.startswith(_IGNORED_PREFIXES):
                continue
            elif kind.startswith(("Fem::Constraint", "Fem::Constant", "Fem::Material")):
                self.warnings.append(
                    f"{_label(obj)} ({kind}) is not supported by Omphys; ignored."
                )
        return kinds

    def choose_physics(self, kinds: dict[str, list[Any]]) -> tuple[str, ...]:
        """Choose the physics: those of the constraints, or the solver's ``Physics``."""
        present: dict[str, list[Any]] = {name: [] for name in PHYSICS_TYPES}
        for kind, physics in _KINDS.values():
            if physics is not None:
                present[physics].extend(kinds[kind])
        if self.bioheat is not None:
            present["heat"].append(self.bioheat)
        choice = str(getattr(self.solver, "Physics", "auto"))
        if choice not in PHYSICS_CHOICES:
            self.errors.append(f"Solver Physics {choice!r} is not one of {PHYSICS_CHOICES}.")
            choice = "auto"
        if choice == "auto":
            if self.eigen:
                chosen: tuple[str, ...] = ("solid",)
            else:
                chosen = tuple(name for name in PHYSICS_TYPES if present[name])
                if not chosen and not self.pdes:
                    chosen = ("heat",)
        else:
            chosen = (choice,)
        for name, objects in present.items():
            if name in chosen:
                continue
            for obj in objects:
                why = (
                    "an Eigenfrequency analysis solves the solid only"
                    if self.eigen and choice == "auto"
                    else f"the solver's Physics is {choice}"
                )
                self.warnings.append(f"{_label(obj)} is a {name} constraint, but {why}; ignored.")
        if self.eigen and chosen != ("solid",):
            self.errors.append(
                "An Eigenfrequency analysis is for solid mechanics: set the solver's Physics "
                "to solid or auto."
            )
        return chosen

    def choose_couplings(self) -> tuple[str, ...]:
        choice = str(getattr(self.solver, "Coupling", "auto"))
        if choice not in COUPLING_CHOICES:
            self.errors.append(f"Solver Coupling {choice!r} is not one of {COUPLING_CHOICES}.")
            return ()
        if choice == "none" or "heat" not in self.active:
            return ()
        couplings = []
        if "solid" in self.active:
            couplings.append("thermal_expansion")
        if "electric" in self.active:
            couplings.append("joule_heating")
        return tuple(couplings)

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

    def assign_regions(self, materials: list[Any]) -> None:
        """Give each material its region and solids; report solids with none or two."""
        if not materials and self.active:
            self.errors.append("The analysis needs at least one material.")
        elif not materials:  # a pde alone: one region, every solid
            self.regions.append(_Region("domain", None, set(), remaining=True))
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

    def material_document(self, material: Any, name: str) -> dict[str, Any]:
        card = dict(getattr(material, "Material", None) or {})
        properties: dict[str, str] = {}

        def take(keys: dict[str, str], required: Iterable[str] = (), why: str = "") -> None:
            for key, omphys_key in keys.items():
                if key in card and str(card[key]).strip():
                    properties[omphys_key] = str(card[key]).strip()
                elif key in required:
                    self.errors.append(f"Material {_label(material)} has no {key}{why}.")

        if "heat" in self.active:
            take(MATERIAL_PROPERTIES, ("ThermalConductivity",))
            if self.transient:
                take(
                    MATERIAL_PROPERTIES,
                    ("Density", "SpecificHeat"),
                    "; a transient analysis needs it",
                )
        if "solid" in self.active:
            model = self.solid_options.get("material_model")
            why = f"; MaterialModel {model} needs it" if model else ""
            take(SOLID_PROPERTIES, ("YoungsModulus", "PoissonRatio"), why)
            if self.needs_density:
                why = " and ".join(self.needs_density)
                take({"Density": "density"}, ("Density",), f"; {why} needs it")
        if "electric" in self.active:
            take(
                ELECTRIC_PROPERTIES,
                ("ElectricalConductivity",),
                " (Omphys solves electric currents in conductors, not electrostatics)",
            )
        if "thermal_expansion" in self.couplings:
            take(EXPANSION_PROPERTIES, ("ThermalExpansionCoefficient",), "; thermal expansion")
        if self.bioheat is not None and (
            self.bioheat_regions is None or name in self.bioheat_regions
        ):
            if self.needs_sar_density:
                take({"Density": "density"}, ("Density",), "; a specific absorption rate needs it")
            properties.update(self.tissue_properties(material, card))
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
        rows = self.amplitude(obj)
        if rows is None:
            return quantity_text(value, unit)
        return {
            "table": {
                "time": [quantity_text(time, "s") for time, _ in rows],
                "value": [quantity_text(value * factor, unit) for _, factor in rows],
            }
        }

    def amplitude(self, obj: Any) -> list[tuple[float, float]] | None:
        """Return the object's amplitude rows (time in s, factor), or ``None`` without one.

        A load with several components asks once per component: each message is kept once.
        """
        if not getattr(obj, "EnableAmplitude", False):
            return None
        if not self.transient:
            kind = "an Eigenfrequency" if self.eigen else "a stationary"
            warning = f"{_label(obj)}: the amplitude is ignored in {kind} analysis."
            if warning not in self.warnings:
                self.warnings.append(warning)
            return None
        try:
            return amplitude_table(list(getattr(obj, "AmplitudeValues", ())))
        except PropertyValueError as problem:
            error = f"{_label(obj)}.AmplitudeValues: {problem}."
            if error not in self.errors:
                self.errors.append(error)
            return None

    def no_amplitude(self, obj: Any) -> None:
        if getattr(obj, "EnableAmplitude", False):
            self.warnings.append(
                f"{_label(obj)}: amplitudes are not supported for convection and radiation; "
                "ignored."
            )

    # ------------------------------------------------------------------ heat

    def heat_physics(self, kinds: dict[str, list[Any]]) -> dict[str, Any]:
        conditions: list[dict[str, Any]] = []
        for obj in kinds["temperature"]:
            conditions.extend(self.temperature(obj))
        for obj in kinds["heat_flux"]:
            conditions.extend(self.heat_flux(obj))
        sources: list[dict[str, Any]] = []
        for obj in kinds["body_heat"]:
            sources.extend(self.body_heat_source(obj))
        physics: dict[str, Any] = {"type": PHYSICS_TYPES["heat"]}
        if self.bioheat is not None:
            physics = self.bioheat_document(sources)
        if conditions:
            physics["boundary_conditions"] = conditions
        if sources:
            physics["sources"] = sources
        initial = self.initial(kinds["initial"])
        if initial is not None:
            physics["initial"] = {"temperature": initial}
        return physics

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

    def initial_value(self, obj: Any) -> float | None:
        # FreeCAD 26.3 calls it InitialTemperature; 1.x initialTemperature.
        prop = "initialTemperature" if hasattr(obj, "initialTemperature") else "InitialTemperature"
        return self.value(obj, prop, "K")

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
        value = self.initial_value(obj)
        return None if value is None else quantity_text(value, "K")

    def regions_of(self, obj: Any, what: str = "a body heat source") -> list[_Region] | None:
        """Regions an object's solids cover; ``None`` if they cut through one."""
        solids = {ref for ref in references(obj) if ref[1].startswith("Solid")}
        if not solids:
            return list(self.regions)
        covered = [r for r in self.regions if r.solids and r.solids <= solids]
        if set().union(*(r.solids for r in covered)) != solids:
            self.errors.append(
                f"{_label(obj)}: {what} must cover whole materials (every solid "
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
                return sum(
                    float(self.element(ref, obj).Volume)
                    for region in regions
                    for ref in region.solids
                )
            return float(self.shape_object.Shape.Volume)
        except (AttributeError, LookupError, TypeError, ValueError) as error:
            self.errors.append(f"{_label(obj)}: cannot measure the volume ({error}).")
            return None

    def element(self, ref: Reference, obj: Any = None) -> Any:
        """Return the sub-shape ``ref`` names (a solid or a face), among the known objects."""
        owner = self.find_object(ref[0], obj)
        if hasattr(owner, "getSubObject"):
            return owner.getSubObject(ref[1])
        return owner.Shape.getElement(ref[1])

    def find_object(self, name: str, obj: Any = None) -> Any:
        candidates = [self.shape_object]
        sources = [region.material for region in self.regions]
        if obj is not None:
            sources.insert(0, obj)
        for source in sources:
            pairs = getattr(source, "References", None) or ()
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

    # ------------------------------------------------------------------ solid

    def solid_physics(self, kinds: dict[str, list[Any]]) -> dict[str, Any]:
        conditions: list[dict[str, Any]] = []
        for obj in kinds["fixed"]:
            conditions.extend(self.fixed(obj))
        for obj in kinds["displacement"]:
            conditions.extend(self.displacement(obj))
        for obj in kinds["force"]:
            conditions.extend(self.force(obj))
        for obj in kinds["pressure"]:
            conditions.extend(self.pressure(obj))
        sources = self.self_weight(kinds["self_weight"])
        if self.eigen:
            self.needs_density.append("an Eigenfrequency analysis")
        physics: dict[str, Any] = {"type": PHYSICS_TYPES["solid"]}
        for setting in catalog.solver_options(PHYSICS_TYPES["solid"]):
            self.solid_options.update(self.option(self.solver, setting))
        if self.solid_options:
            physics["options"] = dict(self.solid_options)
        if conditions:
            physics["boundary_conditions"] = conditions
        if sources:
            physics["sources"] = sources
        if not any(c["type"] in {"fixed", "prescribed_displacement"} for c in conditions):
            self.warnings.append(
                "The solid has no fixed or prescribed displacement: it is free to move as a "
                "rigid body, which a stationary solve cannot resolve."
                if not self.eigen
                else "The solid is free (no support): its first six modes are rigid-body "
                "motions at 0 Hz."
            )
        return physics

    def check_solid_formulation(self, model: dict[str, Any]) -> None:
        """Say which solver properties an incompressible material needs (ADR 0037).

        Read from the finished model, since ``ExtraYaml`` may set any of them.
        """
        document = (model.get("physics") or {}).get(self.labels["solid"])
        if not isinstance(document, dict):
            return
        options = document.get("options")
        discretization = document.get("discretization")
        options = options if isinstance(options, dict) else {}
        discretization = discretization if isinstance(discretization, dict) else {}
        mixed = options.get("formulation") == "mixed"
        incompressible = options.get("material_model") == INCOMPRESSIBLE_MODEL
        if incompressible and not mixed:
            self.errors.append(
                f"MaterialModel {INCOMPRESSIBLE_MODEL} needs the mixed formulation: set the "
                "solver's Formulation to mixed and its ElementDegree to 2."
            )
        elif mixed and discretization.get("degree", 2) != 2:
            self.errors.append(
                "Formulation mixed is solved with elements of degree 2: set the solver's "
                "ElementDegree to 2."
            )

    def fixed(self, obj: Any) -> list[dict[str, Any]]:
        name = self.boundary(obj)
        return [] if name is None else [{"type": "fixed", "boundaries": [name]}]

    def displacement(self, obj: Any) -> list[dict[str, Any]]:
        if getattr(obj, "useFlowSurfaceForce", False):
            self.warnings.append(
                f"{_label(obj)}: the flow surface force (fluid-structure) is not supported; "
                "ignored."
            )
            return []
        components: dict[str, Any] = {}
        for axis in _AXES:
            if getattr(obj, f"{axis}Free", True):
                continue
            if getattr(obj, f"has{axis.upper()}Formula", False):
                self.errors.append(
                    f"{_label(obj)}: a displacement formula ({axis}) is not supported; give a "
                    "value."
                )
                continue
            value = self.value(obj, f"{axis}Displacement", "m", 1e-3)
            if value is not None:
                components[f"displacement_{axis}"] = self.varying(obj, value, "m")
        if any(not getattr(obj, f"rot{axis}Free", True) for axis in _AXES):
            self.warnings.append(
                f"{_label(obj)}: rotations act on beams and shells; ignored on solids."
            )
        if not components:
            self.warnings.append(f"{_label(obj)}: every component is free; ignored.")
            return []
        name = self.boundary(obj)
        if name is None:
            return []
        return [{"type": "prescribed_displacement", "boundaries": [name], **components}]

    def faces_only(self, obj: Any, what: str) -> bool:
        refs = references(obj)
        others = [f"{owner}.{sub}" for owner, sub in refs if not sub.startswith("Face")]
        if others:
            self.errors.append(
                f"{_label(obj)}: Omphys applies {what} on faces only, not on "
                + ", ".join(others)
                + "."
            )
            return False
        return True

    def force(self, obj: Any) -> list[dict[str, Any]]:
        if not self.faces_only(obj, "forces"):
            return []
        force = self.value(obj, "Force", "N", 1e-3)
        direction = _vector(getattr(obj, "DirectionVector", None))
        if direction is None or math.hypot(*direction) == 0.0:
            self.errors.append(f"{_label(obj)}: the force has no direction.")
            return []
        try:
            area = sum(float(self.element(ref, obj).Area) for ref in references(obj))
        except (AttributeError, LookupError, TypeError, ValueError) as error:
            self.errors.append(f"{_label(obj)}: cannot measure the area ({error}).")
            return []
        if force is None:
            return []
        if area <= 0:
            if references(obj):
                self.errors.append(f"{_label(obj)}: the area is zero.")
            else:
                self.warnings.append(f"{_label(obj)} references no face; ignored.")
            return []
        name = self.boundary(obj)
        if name is None:
            return []
        length = math.hypot(*direction)
        # Total force over the total area (N/mm^2 -> Pa), along the unit direction.
        traction = force / area * 1e6
        components = {
            f"traction_{axis}": self.varying(obj, traction * d / length, "Pa")
            for axis, d in zip(_AXES, direction, strict=True)
            if abs(d / length) > 1e-15
        }
        return [{"type": "traction", "boundaries": [name], **components}]

    def pressure(self, obj: Any) -> list[dict[str, Any]]:
        if not self.faces_only(obj, "pressures"):
            return []
        # FreeCAD's internal pressure unit is kg/(mm*s^2) = kPa.
        value = self.value(obj, "Pressure", "Pa", 1e3)
        name = self.boundary(obj)
        if name is None or value is None:
            return []
        # Same sign: a positive pressure pushes on the face; Reversed pulls.
        if getattr(obj, "Reversed", False):
            value = -value
        return [
            {"type": "pressure", "boundaries": [name], "pressure": self.varying(obj, value, "Pa")}
        ]

    def self_weight(self, objects: list[Any]) -> list[dict[str, Any]]:
        if not objects:
            return []
        obj = objects[0]
        if len(objects) > 1:
            self.warnings.append(f"Several self weights; Omphys takes {_label(obj)}.")
        self.needs_density.append("self weight")
        gravity = self.value(obj, "GravityAcceleration", "m/s^2", 1e-3)
        direction = _vector(getattr(obj, "GravityDirection", (0.0, 0.0, -1.0)))
        if direction is None or math.hypot(*direction) == 0.0:
            self.errors.append(f"{_label(obj)}: the gravity has no direction.")
            return []
        if gravity is None:
            return []
        length = math.hypot(*direction)
        components = {
            f"acceleration_{axis}": quantity_text(gravity * d / length, "m/s^2")
            for axis, d in zip(_AXES, direction, strict=True)
            if abs(d / length) > 1e-15
        }
        return [{"type": "gravity", **components}]

    # ------------------------------------------------------------------ electric

    def electric_physics(self, kinds: dict[str, list[Any]]) -> dict[str, Any]:
        conditions: list[dict[str, Any]] = []
        for obj in kinds["potential"]:
            conditions.extend(self.potential(obj))
        for obj in kinds["current_density"]:
            conditions.extend(self.current_density(obj))
        physics: dict[str, Any] = {"type": PHYSICS_TYPES["electric"]}
        if conditions:
            physics["boundary_conditions"] = conditions
        if not any(c["type"] == "electric_potential" for c in conditions):
            self.errors.append(
                "Electric currents need at least one electric potential (a Dirichlet "
                "ConstraintElectrostaticPotential), else the potential is undefined."
            )
        return physics

    def potential(self, obj: Any) -> list[dict[str, Any]]:
        condition = str(getattr(obj, "BoundaryCondition", "Dirichlet"))
        if condition != "Dirichlet":
            self.warnings.append(
                f"{_label(obj)}: a {condition} condition (electric flux density, "
                "electrostatics) has no Omphys equivalent; ignored."
            )
            return []
        if not getattr(obj, "PotentialEnabled", True):
            self.warnings.append(f"{_label(obj)}: the potential is not enabled; ignored.")
            return []
        for option in _POTENTIAL_OPTIONS:
            if getattr(obj, option, False):
                self.warnings.append(f"{_label(obj)}: {option} is not supported; ignored.")
        # FreeCAD's internal potential unit is kg*mm^2/(s^3*A) = 1e-6 V.
        value = self.value(obj, "Potential", "V", 1e-6)
        name = self.boundary(obj)
        if name is None or value is None:
            return []
        return [
            {
                "type": "electric_potential",
                "boundaries": [name],
                "electric_potential": quantity_text(value, "V"),
            }
        ]

    def current_density(self, obj: Any) -> list[dict[str, Any]]:
        mode = str(getattr(obj, "Mode", "Custom"))
        if mode != "Normal":
            self.warnings.append(
                f"{_label(obj)}: a current density vector (mode {mode}) is not supported; use "
                "the Normal mode; ignored."
            )
            return []
        imaginary = getattr(obj, "NormalCurrentDensity_im", None)
        if imaginary is not None and self.value(obj, "NormalCurrentDensity_im", "A/m^2", 1e6):
            self.warnings.append(
                f"{_label(obj)}: the imaginary part (AC) is ignored; Omphys solves DC currents."
            )
        # FreeCAD's internal current density unit is A/mm^2.
        value = self.value(obj, "NormalCurrentDensity_re", "A/m^2", 1e6)
        name = self.boundary(obj)
        if name is None or value is None:
            return []
        # Same sign as Elmer's Current Density: positive enters the body.
        return [
            {
                "type": "normal_current_density",
                "boundaries": [name],
                "current_density": quantity_text(value, "A/m^2"),
            }
        ]

    # ------------------------------------------------------------------ Omphys objects

    def read_omphys_physics(self, objects: list[Any]) -> None:
        """Sort the *Omphys physics* objects: at most one ``bioheat``, any number of ``pde``."""
        offered = catalog.physics_types()
        for obj in objects:
            kind = str(getattr(obj, "PhysicsType", ""))
            if kind not in offered:
                self.warnings.append(
                    f"{_label(obj)}: Omphys physics {kind!r} is not one this add-on offers "
                    f"({', '.join(offered)}); ignored."
                )
            elif self.eigen:
                self.warnings.append(
                    f"{_label(obj)}: an Eigenfrequency analysis solves the solid only; ignored."
                )
            elif kind == "bioheat" and self.bioheat is not None:
                self.errors.append(
                    f"Only one bioheat physics per analysis: {_label(self.bioheat)} and "
                    f"{_label(obj)}."
                )
            elif kind == "bioheat":
                self.bioheat = obj
            else:
                self.pdes.append(obj)

    def setting(self, obj: Any, setting: catalog.Setting) -> Any:
        """Return the model value of an *Omphys physics* property (``None``: unset)."""
        return self.text_value(obj, setting.property)

    def option(self, obj: Any, setting: catalog.Setting) -> dict[str, str]:
        """Return ``{key: choice}`` of an option property; empty when it is the default."""
        choice = str(getattr(obj, setting.property, setting.default) or setting.default)
        if choice not in setting.choices:
            self.errors.append(
                f"{_label(obj)}.{setting.property} {choice!r} is not one of {setting.choices}."
            )
            return {}
        return {} if choice == setting.default else {setting.key: choice}

    def text_value(self, obj: Any, prop: str) -> Any:
        value = setting_value(str(getattr(obj, prop, "") or ""))
        if isinstance(value, str) and value.startswith("{"):
            try:
                return extra_yaml.parse(value)
            except extra_yaml.ExtraYamlError as error:
                self.errors.append(f"{_label(obj)}.{prop}: {error}.")
                return None
        return value

    def physics_regions(self, obj: Any) -> list[str] | None:
        """Region names an *Omphys physics* object is limited to; ``None``: every region."""
        if not references(obj):
            return None
        refs = references(obj)
        if any(not sub.startswith("Solid") for _, sub in refs):
            self.warnings.append(
                f"{_label(obj)}: only solids limit a physics; its other references are ignored."
            )
        covered = self.regions_of(obj, "a physics")
        return None if covered is None else [r.name for r in covered]

    def bioheat_document(self, sources: list[dict[str, Any]]) -> dict[str, Any]:
        """Pennes bioheat: the heat physics plus the object's parameters, options and sources."""
        obj = self.bioheat
        document: dict[str, Any] = {"type": "bioheat"}
        regions = self.physics_regions(obj)
        if regions is not None:
            document["regions"] = regions
            self.bioheat_regions = set(regions)
        parameters: dict[str, Any] = {}
        options: dict[str, str] = {}
        for setting in catalog.settings("bioheat"):
            if setting.place == "parameter":
                value = self.setting(obj, setting)
                if value is not None:
                    parameters[setting.key] = value
                elif setting.required:
                    self.errors.append(
                        f"{_label(obj)}: {setting.property} is required "
                        f"({setting.description} Unit: {setting.unit})."
                    )
            elif setting.place == "option":
                options.update(self.option(obj, setting))
            elif setting.place == "source":
                value = self.setting(obj, setting)
                if value is None:
                    continue
                source: dict[str, Any] = {"type": setting.source}
                if regions is not None:
                    source["regions"] = list(regions)
                source[setting.key] = value
                sources.append(source)
                if setting.source == "specific_absorption_rate":
                    self.needs_sar_density = True
        if options:
            document["options"] = options
        if parameters:
            document["parameters"] = parameters
        return document

    def tissue_properties(self, material: Any, card: dict[str, Any]) -> dict[str, Any]:
        """Return a material's bioheat properties: its card's, else the object's."""
        properties: dict[str, Any] = {}
        for setting in catalog.settings("bioheat"):
            if setting.place != "material":
                continue
            own = next(
                (
                    str(card[key]).strip()
                    for key in (setting.key, setting.property)
                    if key in card and str(card[key]).strip()
                ),
                None,
            )
            value = own if own is not None else self.setting(self.bioheat, setting)
            if value is not None:
                properties[setting.key] = value
            elif setting.required:
                self.errors.append(
                    f"Material {_label(material)} has no {setting.key}: set "
                    f"{setting.property} on {_label(self.bioheat)} (every material) or the "
                    f"key {setting.key} in the material card ({setting.unit})."
                )
        return properties

    def pde_documents(self, boundaries: list[Any]) -> dict[str, Any]:
        """One ``pde`` physics per object, with the boundary conditions that name it."""
        documents: dict[str, Any] = {}
        owners: dict[int, list[Any]] = {id(obj): [] for obj in self.pdes}
        for condition in boundaries:
            target = self.boundary_target(condition)
            if target is not None:
                owners[id(target)].append(condition)
        taken = set(self.labels[name] for name in self.active)
        for obj in self.pdes:
            label = identifier(_label(obj))
            if label in taken or label in documents:
                self.errors.append(
                    f"{_label(obj)}: the physics label {label!r} is taken; rename the object."
                )
                continue
            documents[label] = self.pde_document(obj, owners[id(obj)])
        return documents

    def boundary_target(self, condition: Any) -> Any:
        linked = getattr(condition, "Physics", None)
        if linked is not None:
            for obj in self.pdes:
                if obj is linked or str(getattr(obj, "Name", "")) == str(linked.Name):
                    return obj
            self.warnings.append(
                f"{_label(condition)}: its Physics {_label(linked)} is not a pde physics of "
                "the analysis; ignored."
            )
            return None
        if len(self.pdes) == 1:
            return self.pdes[0]
        if not self.pdes:
            self.warnings.append(
                f"{_label(condition)}: an Omphys boundary condition needs a pde physics in "
                "the analysis; ignored."
            )
        else:
            self.errors.append(
                f"{_label(condition)}: several pde physics; set its Physics to one of them."
            )
        return None

    def pde_document(self, obj: Any, conditions: list[Any]) -> dict[str, Any]:
        """Write the ``pde`` physics of one object: regions, equation, conditions, initial."""
        settings = catalog.settings("pde")
        form = str(getattr(obj, "Form", "coefficient") or "coefficient")
        field_name = str(getattr(obj, "Field", "") or "u").strip()
        equation: dict[str, Any] = {"form": form, "field": field_name}
        for setting in settings:
            if setting.place == "equation" and setting.key not in ("form", "field"):
                text = str(getattr(obj, setting.property, "") or setting.default).strip()
                equation[setting.key] = text or setting.default
        coefficients: dict[str, Any] = {}
        for setting in settings:
            if setting.place != "coefficient":
                continue
            value = self.setting(obj, setting)
            if value is None:
                continue
            if form not in setting.forms:
                self.warnings.append(
                    f"{_label(obj)}: {setting.property} belongs to the "
                    f"{' and '.join(setting.forms)} form, not the {form} form; ignored."
                )
                continue
            coefficients[setting.key] = value
        for setting in settings:
            if setting.place != "weak":
                continue
            value = self.setting(obj, setting)
            if value is None:
                if form == "weak":
                    self.errors.append(f"{_label(obj)}: the weak form needs {setting.property}.")
            elif form == "weak":
                equation[setting.key] = value
            else:
                self.warnings.append(
                    f"{_label(obj)}: {setting.property} belongs to the weak form, not the "
                    f"{form} form; ignored."
                )
        equation["coefficients"] = coefficients
        document: dict[str, Any] = {"type": "pde"}
        regions = self.physics_regions(obj)
        if regions is not None:
            document["regions"] = regions
        document["equation"] = equation
        written = [self.pde_condition(c, field_name) for c in conditions]
        if any(written):
            document["boundary_conditions"] = [c for c in written if c]
        initial = self.text_value(obj, "InitialValue")
        if initial is not None:
            document["initial"] = {field_name: initial}
        return document

    def pde_condition(self, obj: Any, field_name: str) -> dict[str, Any] | None:
        kind = str(getattr(obj, "Kind", "dirichlet") or "dirichlet")
        if kind not in BOUNDARY_KINDS:
            self.errors.append(f"{_label(obj)}.Kind {kind!r} is not one of {BOUNDARY_KINDS}.")
            return None
        value = self.text_value(obj, "Value")
        absorption = self.text_value(obj, "Absorption")
        if kind == "dirichlet" and value is None:
            self.errors.append(f"{_label(obj)}: a dirichlet condition needs a Value.")
            return None
        name = self.boundary(obj)
        if name is None:
            return None
        if kind == "dirichlet":
            if absorption is not None:
                self.warnings.append(f"{_label(obj)}: Absorption is for flux; ignored.")
            return {"type": "dirichlet", "boundaries": [name], field_name: value}
        condition: dict[str, Any] = {"type": "flux", "boundaries": [name]}
        if value is not None:
            condition["flux"] = value
        if absorption is not None:
            condition["absorption"] = absorption
        return condition

    def merge_extra(self, model: dict[str, Any]) -> list[str]:
        """Lay the solver's ``ExtraYaml`` over the model; return the keys it set."""
        text = extra_yaml.text_of(getattr(self.solver, "ExtraYaml", None))
        try:
            extra = extra_yaml.parse(text)
        except extra_yaml.ExtraYamlError as error:
            self.errors.append(f"Solver ExtraYaml: {error}.")
            return []
        return extra_yaml.merge(model, extra)

    def check_extra_degree(self, model: dict[str, Any]) -> None:
        """Warn of a solid of ``ExtraYaml`` without an element degree (ADR 0091).

        The add-on writes that of its own; one added in a document of Omphys 1.x had 1 there.
        """
        physics = model.get("physics")
        if model.get("schema_version") != MODEL_SCHEMA_VERSION or not isinstance(physics, dict):
            return  # a version of its own, which the engine reads with its own default
        for label, document in physics.items():
            if not isinstance(document, dict):
                continue
            if not str(document.get("type", "")).startswith("solid_mechanics"):
                continue
            discretization = document.get("discretization")
            if discretization is None or (
                isinstance(discretization, dict) and "degree" not in discretization
            ):
                self.warnings.append(
                    f"ExtraYaml: the solid {label} gives no element degree and has 2; in Omphys "
                    "1.x it had 1. Write discretization: {degree: 2}, or 1 for the results of "
                    "before."
                )

    # ------------------------------------------------------------------ couplings

    def coupling_documents(self, initial: list[Any]) -> dict[str, Any]:
        documents: dict[str, Any] = {}
        for coupling in self.couplings:
            name = COUPLING_NAMES[coupling]
            if coupling == "thermal_expansion":
                document: dict[str, Any] = {
                    "type": coupling,
                    "physics": {"heat": self.labels["heat"], "solid": self.labels["solid"]},
                }
                reference = self.initial_value(initial[0]) if initial else None
                if not initial:
                    self.errors.append(
                        "Thermal expansion needs a ConstraintInitialTemperature: its "
                        "temperature is the stress-free reference temperature (as for CalculiX)."
                    )
                document["reference_temperature"] = quantity_text(reference or 293.15, "K")
            else:
                document = {
                    "type": coupling,
                    "physics": {
                        "electric": self.labels["electric"],
                        "heat": self.labels["heat"],
                    },
                }
            documents[name] = document
        return documents

    def coupling_strategy(self) -> str:
        strategy = str(getattr(self.solver, "CouplingStrategy", "segregated"))
        if strategy not in COUPLING_STRATEGIES:
            self.errors.append(
                f"Solver CouplingStrategy {strategy!r} is not one of {COUPLING_STRATEGIES}."
            )
            return "segregated"
        return strategy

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
        if "solid" in self.active and number not in SOLID_DEGREES:
            self.errors.append(
                f"Solver ElementDegree {degree!r}: solid mechanics offers {SOLID_DEGREES}."
            )
            return 1
        return int(degree)

    def step(self) -> dict[str, Any]:
        if self.eigen:
            modes = int(getattr(self.solver, "EigenmodesCount", 6) or 6)
            if modes < 1:
                self.errors.append("Solver EigenmodesCount must be at least 1.")
            return {"type": "eigenfrequency", "modes": max(modes, 1)}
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
    """Translate the members of a FEM analysis into an Omphys model.

    Parameters
    ----------
    members : iterable
        The analysis members (``analysis.Group``): mesh, materials, constraints;
        solvers, results and unknown objects are skipped.
    solver : Any
        The Omphys solver object, with ``AnalysisType``, ``EndTime``,
        ``TimeStep``, ``TimeScheme``, ``OutputEvery``, ``ElementDegree``,
        ``EigenmodesCount``, ``Physics``, ``Coupling``, ``CouplingStrategy``,
        ``MaterialModel``, ``Formulation`` and ``StressField``; missing properties take
        their defaults
        (stationary, degree 1, physics and couplings from the constraints).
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
    "COUPLING_CHOICES",
    "COUPLING_STRATEGIES",
    "DEGREES",
    "OUTPUT_FORMATS",
    "PHYSICS_CHOICES",
    "TIME_SCHEMES",
    "PhysicalGroup",
    "Translation",
    "fem_type",
    "references",
    "translate",
]
