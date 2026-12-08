"""The ``SimulationModel`` aggregate root.

It gathers the geometry, the material assignments, the physics setups and the
studies of one simulation, and is only valid when every cross-reference holds.
Each part validates itself on construction; this module checks how the parts
fit together and reports every problem at once (RNF-11).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

from omphys.domain.geometry import Geometry, MeshSpec
from omphys.domain.materials import ConstantModel, Material, Property
from omphys.domain.physics import ParameterSpec, PhysicsSetup
from omphys.domain.shared import (
    DomainError,
    Identifier,
    InvariantViolationError,
    Quantity,
    UnknownEntityError,
)
from omphys.domain.study import Study, Transient


class ModelValidationError(InvariantViolationError):
    """Raised when the parts of a model do not fit together.

    Attributes
    ----------
    problems : tuple of str
        Every problem found, one sentence each.
    """

    def __init__(self, problems: Iterable[str]) -> None:
        self.problems = tuple(problems)
        lines = "\n".join(f"- {problem}" for problem in self.problems)
        super().__init__(f"the model has {len(self.problems)} problem(s):\n{lines}")


def _repeated(items: Iterable[object]) -> list[str]:
    return sorted(str(item) for item, count in Counter(items).items() if count > 1)


def _listing(names: Iterable[object]) -> str:
    return ", ".join(str(name) for name in names) or "(none)"


@dataclass(frozen=True, slots=True)
class MaterialAssignment:
    """A material assigned to one or more regions (RF-09).

    Parameters
    ----------
    label : Identifier
        Name of the assignment in the model (e.g. ``liver``).
    material : Material
        The material, with any model overrides already applied.
    regions : tuple of Identifier
        Regions made of this material; at least one, no repeats.

    Raises
    ------
    InvariantViolationError
        If there is no region or one repeats.
    """

    label: Identifier
    material: Material
    regions: tuple[Identifier, ...]

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "regions", tuple(self.regions))
        if not self.regions:
            msg = f"material assignment {self.label} needs at least one region"
            raise InvariantViolationError(msg)
        if repeated := _repeated(self.regions):
            msg = f"material assignment {self.label} repeats regions: {', '.join(repeated)}"
            raise InvariantViolationError(msg)


@dataclass(frozen=True, slots=True)
class SimulationModel:
    """Everything needed to run one simulation; the aggregate root of the domain.

    Parameters
    ----------
    name : Identifier
        Model name.
    geometry : Geometry
        Regions and boundaries.
    materials : tuple of MaterialAssignment
        Which material each region is made of. A region gets at most one material.
    physics : tuple of PhysicsSetup
        At least one; unique labels.
    studies : tuple of Study
        At least one; unique names.
    mesh : MeshSpec, optional
        Meshing settings; mesher defaults if omitted.
    description : str, optional
        Free text.

    Raises
    ------
    ModelValidationError
        With every problem found: unknown regions or boundaries, regions
        without material or with two, missing or ill-dimensioned material
        properties, unknown physics in a study, a transient step whose
        fields have no initial value, or a material that lacks a property its
        physics needs in transient steps (``ParameterSpec.needed_by_transient``).
    """

    name: Identifier
    geometry: Geometry
    materials: tuple[MaterialAssignment, ...]
    physics: tuple[PhysicsSetup, ...]
    studies: tuple[Study, ...]
    mesh: MeshSpec = field(default_factory=MeshSpec)
    description: str = ""

    def __post_init__(self) -> None:
        """Check that the parts fit together."""
        for attr in ("materials", "physics", "studies"):
            object.__setattr__(self, attr, tuple(getattr(self, attr)))
        problems = [
            *self._check_labels(),
            *self._check_material_regions(),
            *self._check_physics_references(),
            *self._check_material_properties(),
            *self._check_studies(),
        ]
        if problems:
            raise ModelValidationError(problems)

    # ------------------------------------------------------------ queries

    def material_of(self, region: Identifier | str) -> Material | None:
        """Return the material of a region, or ``None`` if it has none."""
        wanted = Identifier(str(region))
        for assignment in self.materials:
            if wanted in assignment.regions:
                return assignment.material
        return None

    def physics_setup(self, label: Identifier | str) -> PhysicsSetup:
        """Return a physics setup by label.

        Raises
        ------
        UnknownEntityError
            If there is no such setup.
        """
        wanted = Identifier(str(label))
        for setup in self.physics:
            if setup.label == wanted:
                return setup
        available = _listing(p.label for p in self.physics)
        msg = f"unknown physics {str(wanted)!r}; physics: {available}"
        raise UnknownEntityError(msg)

    def regions_of(self, setup: PhysicsSetup) -> tuple[Identifier, ...]:
        """Regions where a physics applies: its own list, or every region if empty."""
        return setup.regions or self.geometry.region_names

    # ------------------------------------------------------------ checks

    def _check_labels(self) -> list[str]:
        problems = []
        if not self.physics:
            problems.append("the model needs at least one physics")
        if not self.studies:
            problems.append("the model needs at least one study")
        groups = [
            ("material assignment labels", [m.label for m in self.materials]),
            ("physics labels", [p.label for p in self.physics]),
            ("study names", [s.name for s in self.studies]),
        ]
        for what, names in groups:
            if repeated := _repeated(names):
                problems.append(f"repeated {what}: {', '.join(repeated)}")
        return problems

    def _check_material_regions(self) -> list[str]:
        problems = []
        owners: dict[Identifier, list[Identifier]] = {}
        for assignment in self.materials:
            for region in assignment.regions:
                if not self.geometry.has_region(region):
                    problems.append(
                        f"material assignment {assignment.label}: unknown region {region}; "
                        f"regions: {_listing(self.geometry.region_names)}"
                    )
                owners.setdefault(region, []).append(assignment.label)
        for region, labels in owners.items():
            if len(labels) > 1:
                problems.append(f"region {region} has more than one material: {_listing(labels)}")
        return problems

    def _check_physics_references(self) -> list[str]:
        problems = []
        for setup in self.physics:
            for region in setup.referenced_regions:
                if not self.geometry.has_region(region):
                    problems.append(
                        f"physics {setup.label}: unknown region {region}; "
                        f"regions: {_listing(self.geometry.region_names)}"
                    )
            for boundary in setup.referenced_boundaries:
                if not self.geometry.has_boundary(boundary):
                    problems.append(
                        f"physics {setup.label}: unknown boundary {boundary}; "
                        f"boundaries: {_listing(self.geometry.boundary_names)}"
                    )
        return problems

    def _check_material_properties(self) -> list[str]:
        problems = []
        for setup in self.physics:
            specs = setup.interface.material_properties
            if not specs:
                continue
            for region in self.regions_of(setup):
                if not self.geometry.has_region(region):
                    continue  # already reported
                material = self.material_of(region)
                if material is None:
                    needed = _listing(s.name for s in specs if s.required)
                    problems.append(
                        f"physics {setup.label}: region {region} has no material (needs {needed})"
                    )
                    continue
                for spec in specs:
                    problems.extend(_check_property(setup, region, material, spec))
        return problems

    def _check_studies(self) -> list[str]:
        problems = []
        labels = {p.label for p in self.physics}
        reported: set[tuple[Identifier, Identifier, Identifier]] = set()
        for study in self.studies:
            solved: set[Identifier] = set()
            for number, step in enumerate(study.steps, start=1):
                where = f"study {study.name}, step {number}"
                unknown = [p for p in step.physics if p not in labels]
                if unknown:
                    problems.append(
                        f"{where}: unknown physics {_listing(unknown)}; "
                        f"physics: {_listing(p.label for p in self.physics)}"
                    )
                in_step = [p for p in self.physics if not step.physics or p.label in step.physics]
                if isinstance(step, Transient):
                    problems.extend(_check_initial_values(where, in_step, solved))
                    problems.extend(self._check_transient_properties(where, in_step, reported))
                solved.update(p.label for p in in_step)
        return problems

    def _check_transient_properties(
        self,
        where: str,
        in_step: list[PhysicsSetup],
        reported: set[tuple[Identifier, Identifier, Identifier]],
    ) -> list[str]:
        """Report properties needed by transient steps that a material lacks.

        Each (physics, region, property) is reported once, at the first
        transient step that needs it. Regions that are unknown or have no
        material were already reported by ``_check_material_properties``.
        """
        problems = []
        for setup in in_step:
            specs = [s for s in setup.interface.material_properties if s.needed_by_transient]
            for region in self.regions_of(setup):
                material = self.material_of(region)
                if material is None or not self.geometry.has_region(region):
                    continue
                for spec in specs:
                    key = (setup.label, region, spec.name)
                    if material.has_property(spec.name) or key in reported:
                        continue
                    reported.add(key)
                    problems.append(
                        f"{where}: physics {setup.label}: material {material.id} in region "
                        f"{region} lacks {spec.name} (needed by transient steps)"
                    )
        return problems


def _check_property(
    setup: PhysicsSetup, region: Identifier, material: Material, spec: ParameterSpec
) -> list[str]:
    where = f"physics {setup.label}: material {material.id} in region {region}"
    if not material.has_property(spec.name):
        return [f"{where} lacks {spec.name}"] if spec.required else []
    prop: Property = material.get_property(spec.name)
    values: tuple[Quantity, ...] = (
        (prop.model.value,) if isinstance(prop.model, ConstantModel) else prop.model.values
    )
    try:
        for value in values:
            spec.check(value)
    except DomainError as error:
        return [f"{where}: {error}"]
    return []


def _check_initial_values(
    where: str, in_step: list[PhysicsSetup], solved: set[Identifier]
) -> list[str]:
    problems = []
    for setup in in_step:
        if setup.label in solved:
            continue  # starts from the previous step's result
        given = {ic.variable for ic in setup.initial_conditions}
        missing = [v.name for v in setup.interface.variables if v.name not in given]
        if missing:
            problems.append(
                f"{where}: physics {setup.label} needs an initial value for "
                f"{_listing(missing)} (or a previous step that solves it)"
            )
    return problems
