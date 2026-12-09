"""The ``SimulationModel`` aggregate root.

It gathers the geometry, the material assignments, the physics setups and the
studies of one simulation, and is only valid when every cross-reference holds.
Each part validates itself on construction; this module checks how the parts
fit together and reports every problem at once (RNF-11).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field, replace

from omphys.domain.expressions import (
    TABLE_TIME,
    Dependence,
    Expression,
    ExpressionError,
    check,
)
from omphys.domain.geometry import Geometry, MeshSpec, Space
from omphys.domain.materials import (
    ConstantModel,
    Extrapolation,
    Material,
    Property,
    TabulatedModel,
)
from omphys.domain.physics import Finding, ParameterSpec, PhysicsSetup, Placement, Severity
from omphys.domain.results import OutputSettings, Probe
from omphys.domain.shared import (
    DomainError,
    Identifier,
    InvariantViolationError,
    Quantity,
    UnknownEntityError,
)
from omphys.domain.study import Study, Transient

ProblemPath = tuple[str | int, ...]
"""Where a problem is in the model, as keys and indices, e.g. ``("physics", "heat")``.

The keys follow the model file layout (``materials``, ``physics``,
``studies``...), so a reader can turn them into a line number.
"""


class ModelValidationError(InvariantViolationError):
    """Raised when the parts of a model do not fit together.

    Parameters
    ----------
    problems : iterable of str or (str, ProblemPath)
        Every problem found, one sentence each, optionally with its path.

    Attributes
    ----------
    problems : tuple of str
        Every problem found, one sentence each.
    paths : tuple of ProblemPath
        Where each problem is (same order; empty when not known).
    """

    def __init__(self, problems: Iterable[str | tuple[str, ProblemPath]]) -> None:
        pairs = [(p, ()) if isinstance(p, str) else p for p in problems]
        self.problems = tuple(message for message, _ in pairs)
        self.paths: tuple[ProblemPath, ...] = tuple(path for _, path in pairs)
        lines = "\n".join(f"- {problem}" for problem in self.problems)
        super().__init__(f"the model has {len(self.problems)} problem(s):\n{lines}")


Located = tuple[str, ProblemPath]
"""A problem message and where it is."""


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
    probes : tuple of Probe, optional
        Points and lines where every solved field is sampled (ADR 0019);
        unique names, as many coordinates as the space, ``r >= 0`` on
        axisymmetric models.
    output : OutputSettings, optional
        File formats of the solved fields; XDMF alone if omitted.

    Raises
    ------
    ModelValidationError
        With every problem found: unknown regions or boundaries, regions
        without material or with two, missing or ill-dimensioned material
        properties, unknown physics in a study, a transient step whose
        fields have no initial value, a material that lacks a property its
        physics needs in transient steps (``ParameterSpec.needed_by_transient``),
        or values that vary (ADR 0015) in a coordinate the space lacks, in time
        in a physics no transient step solves, or a time table with
        ``extrapolation: error`` that does not cover the times it is used at,
        probes with a repeated name, the wrong number of coordinates or a
        negative radius, and conditions in the wrong place (ADR 0020): a type
        meant for outer boundaries on an interface or the other way round, a
        condition on an interface with a side outside the physics' regions,
        or an interface value that depends on a solved field; and the errors
        of each physics' own rules (:attr:`PhysicsInterface.rules`, see
        :meth:`findings`).
    """

    name: Identifier
    geometry: Geometry
    materials: tuple[MaterialAssignment, ...]
    physics: tuple[PhysicsSetup, ...]
    studies: tuple[Study, ...]
    mesh: MeshSpec = field(default_factory=MeshSpec)
    description: str = ""
    probes: tuple[Probe, ...] = ()
    output: OutputSettings = field(default_factory=OutputSettings)

    def __post_init__(self) -> None:
        """Check that the parts fit together."""
        for attr in ("materials", "physics", "studies", "probes"):
            object.__setattr__(self, attr, tuple(getattr(self, attr)))
        problems = [
            *self._check_labels(),
            *self._check_material_regions(),
            *self._check_physics_references(),
            *self._check_material_properties(),
            *self._check_studies(),
            *self._check_varying_values(),
            *self._check_probes(),
            *self._check_placements(),
            *(
                (finding.message, finding.path)
                for finding in self.findings()
                if finding.severity is Severity.ERROR
            ),
        ]
        if problems:
            raise ModelValidationError(problems)

    # ------------------------------------------------------------ queries

    def findings(self) -> tuple[Finding, ...]:
        """Return what the rules of each physics find, located in the model file.

        Each :class:`Finding` of :meth:`PhysicsSetup.findings` gets the physics
        label in front of its message and ``("physics", <label>)`` in front of
        its path. Errors make the model invalid (they are raised on
        construction); warnings and notes are for the validation report.
        """
        return tuple(
            replace(
                finding,
                message=f"physics {setup.label}: {finding.message}",
                path=("physics", str(setup.label), *finding.path),
            )
            for setup in self.physics
            for finding in setup.findings(self.geometry.space)
        )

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

    def _assignment_of(self, region: Identifier) -> Identifier | None:
        """Label of the (first) material assignment of a region."""
        for assignment in self.materials:
            if region in assignment.regions:
                return assignment.label
        return None

    def _check_labels(self) -> list[Located]:
        problems: list[Located] = []
        if not self.physics:
            problems.append(("the model needs at least one physics", ()))
        if not self.studies:
            problems.append(("the model needs at least one study", ()))
        groups = [
            ("material assignment labels", [m.label for m in self.materials]),
            ("physics labels", [p.label for p in self.physics]),
            ("study names", [s.name for s in self.studies]),
        ]
        for what, names in groups:
            if repeated := _repeated(names):
                problems.append((f"repeated {what}: {', '.join(repeated)}", ()))
        return problems

    def _check_material_regions(self) -> list[Located]:
        problems: list[Located] = []
        owners: dict[Identifier, list[Identifier]] = {}
        for assignment in self.materials:
            where: ProblemPath = ("materials", str(assignment.label), "regions")
            for region in assignment.regions:
                if not self.geometry.has_region(region):
                    problems.append(
                        (
                            f"material assignment {assignment.label}: unknown region {region}; "
                            f"regions: {_listing(self.geometry.region_names)}",
                            where,
                        )
                    )
                owners.setdefault(region, []).append(assignment.label)
        for region, labels in owners.items():
            if len(labels) > 1:
                problems.append(
                    (
                        f"region {region} has more than one material: {_listing(labels)}",
                        ("materials", str(labels[1]), "regions"),
                    )
                )
        return problems

    def _check_physics_references(self) -> list[Located]:
        problems: list[Located] = []
        for setup in self.physics:
            base: ProblemPath = ("physics", str(setup.label))
            # First place each name appears, for the problem's path.
            regions: dict[Identifier, ProblemPath] = {}
            for region in setup.regions:
                regions.setdefault(region, (*base, "regions"))
            for index, source in enumerate(setup.sources):
                for region in source.regions:
                    regions.setdefault(region, (*base, "sources", index, "regions"))
            boundaries: dict[Identifier, ProblemPath] = {}
            for index, condition in enumerate(setup.boundary_conditions):
                for boundary in condition.boundaries:
                    path = (*base, "boundary_conditions", index, "boundaries")
                    boundaries.setdefault(boundary, path)
            for region in setup.referenced_regions:
                if not self.geometry.has_region(region):
                    problems.append(
                        (
                            f"physics {setup.label}: unknown region {region}; "
                            f"regions: {_listing(self.geometry.region_names)}",
                            regions.get(region, base),
                        )
                    )
            for boundary in setup.referenced_boundaries:
                if not self.geometry.has_boundary(boundary):
                    problems.append(
                        (
                            f"physics {setup.label}: unknown boundary {boundary}; "
                            f"boundaries: {_listing(self.geometry.boundary_names)}",
                            boundaries.get(boundary, base),
                        )
                    )
        return problems

    def _check_material_properties(self) -> list[Located]:
        problems: list[Located] = []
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
                        (
                            f"physics {setup.label}: region {region} has no material "
                            f"(needs {needed})",
                            ("physics", str(setup.label)),
                        )
                    )
                    continue
                label = self._assignment_of(region)
                where: ProblemPath = ("materials", str(label)) if label else ()
                for spec in specs:
                    problems.extend(
                        (message, where)
                        for message in _check_property(setup, region, material, spec)
                    )
        return problems

    def _check_studies(self) -> list[Located]:
        problems: list[Located] = []
        labels = {p.label for p in self.physics}
        reported: set[tuple[Identifier, Identifier, Identifier]] = set()
        for study in self.studies:
            solved: set[Identifier] = set()
            for number, step in enumerate(study.steps, start=1):
                where = f"study {study.name}, step {number}"
                path: ProblemPath = ("studies", str(study.name), "steps", number - 1)
                unknown = [p for p in step.physics if p not in labels]
                if unknown:
                    problems.append(
                        (
                            f"{where}: unknown physics {_listing(unknown)}; "
                            f"physics: {_listing(p.label for p in self.physics)}",
                            (*path, "physics"),
                        )
                    )
                in_step = [p for p in self.physics if not step.physics or p.label in step.physics]
                if isinstance(step, Transient):
                    problems.extend(
                        (message, path)
                        for message in _check_initial_values(where, in_step, solved)
                    )
                    problems.extend(self._check_transient_properties(where, in_step, reported))
                    problems.extend(_check_absolute_tolerance(where, step, in_step, path))
                solved.update(p.label for p in in_step)
        return problems

    def _check_varying_values(self) -> list[Located]:
        """Check expressions and tables against the model (ADR 0015)."""
        problems: list[Located] = []
        transient = {
            p.label
            for study in self.studies
            for step in study.steps
            if isinstance(step, Transient)
            for p in self.physics
            if not step.physics or p.label in step.physics
        }
        for setup in self.physics:
            scope = setup.interface.scope(self.geometry.space.coordinates)
            for item in setup.varying_values:
                assert isinstance(item.value, Expression)
                where = f"physics {setup.label}, {item.owner}: {item.name}"
                path: ProblemPath = ("physics", str(setup.label), *item.path)
                try:
                    checked = check(item.value, scope)
                except ExpressionError as error:
                    problems.append((f"{where}: {error}", path))
                    continue
                if Dependence.TIME in checked.depends_on and setup.label not in transient:
                    problems.append(
                        (
                            f"{where} varies in time, but no transient step solves physics "
                            f"{setup.label} (in stationary steps t is the end of the previous "
                            "step, or 0 s)",
                            path,
                        )
                    )
                table = item.value.table
                if (
                    table is not None
                    and table.variable == TABLE_TIME
                    and table.extrapolation is Extrapolation.ERROR
                ):
                    problems.extend(
                        (f"{where}: {message}", path)
                        for message in self._uncovered_times(setup, table.points)
                    )
        return problems

    def _check_probes(self) -> list[Located]:
        """Check probe names and coordinates against the space (ADR 0019)."""
        problems: list[Located] = []
        if repeated := _repeated(p.name for p in self.probes):
            problems.append((f"repeated probe names: {', '.join(repeated)}", ("probes",)))
        space = self.geometry.space
        for probe in self.probes:
            path: ProblemPath = ("probes", str(probe.name), probe.kind)
            if probe.dimension != space.dimension:
                problems.append(
                    (
                        f"probe {probe.name}: a {space.value} model needs "
                        f"{space.dimension} coordinate(s) ({', '.join(space.coordinates)}), "
                        f"got {probe.dimension}",
                        path,
                    )
                )
            elif space is Space.AXISYMMETRIC and any(p[0] < 0 for p in probe.points):
                problems.append((f"probe {probe.name}: the radius r must not be negative", path))
        return problems

    def _check_placements(self) -> list[Located]:
        """Check conditions against outer boundaries and interfaces (ADR 0020, rules 3, 5, 6)."""
        problems: list[Located] = []
        for setup in self.physics:
            covered = set(self.regions_of(setup))
            for index, condition in enumerate(setup.boundary_conditions):
                where = f"physics {setup.label}, boundary condition {condition.type}"
                path: ProblemPath = (
                    "physics",
                    str(setup.label),
                    "boundary_conditions",
                    index,
                )
                placement = setup.interface.boundary_condition_type(condition.type).placement
                on_interface = False
                for name in condition.boundaries:
                    if not self.geometry.has_boundary(name):
                        continue  # already reported
                    boundary = self.geometry.boundary(name)
                    if not placement.allows(interface=boundary.is_interface):
                        problems.append(
                            (_misplaced(where, boundary.name, placement), (*path, "boundaries"))
                        )
                        continue
                    if boundary.sides is None:
                        continue
                    on_interface = True
                    outside = [side for side in boundary.sides if side not in covered]
                    if outside:
                        problems.append(
                            (
                                f"{where}: interface {boundary.name} is between "
                                f"{boundary.sides[0]} and {boundary.sides[1]}, but physics "
                                f"{setup.label} does not cover {_listing(outside)}",
                                (*path, "boundaries"),
                            )
                        )
                if on_interface:
                    problems.extend(self._field_dependent(setup, index, where, path))
        return problems

    def _field_dependent(
        self, setup: PhysicsSetup, index: int, where: str, path: ProblemPath
    ) -> list[Located]:
        """Report interface values that depend on a solved field (ADR 0020, rule 6)."""
        scope = setup.interface.scope(self.geometry.space.coordinates)
        problems: list[Located] = []
        for name, value in setup.boundary_conditions[index].parameters.items:
            if not isinstance(value, Expression):
                continue
            try:
                checked = check(value, scope)
            except ExpressionError:
                continue  # reported by _check_varying_values
            if Dependence.FIELD in checked.depends_on:
                problems.append(
                    (
                        f"{where}: {name} on an interface may vary in space and time, but "
                        "not with a solved field (which side's value would it take?)",
                        (*path, str(name)),
                    )
                )
        return problems

    def _uncovered_times(self, setup: PhysicsSetup, points: tuple[Quantity, ...]) -> list[str]:
        """List the times a physics is solved at that a time table does not cover.

        A transient step solves its span; a stationary step solves at the end of
        the previous step of its study, or at 0 s (ADR 0015, answer 6).
        """
        low, high = points[0].si_value, points[-1].si_value
        problems = []
        for study in self.studies:
            now = 0.0
            for number, step in enumerate(study.steps, start=1):
                if isinstance(step, Transient):
                    first, last = step.span.start.si_value, step.span.end.si_value
                else:
                    first = last = now
                solves = not step.physics or setup.label in step.physics
                if solves and (first < low or last > high):
                    problems.append(
                        f"its table covers {low:g} s to {high:g} s with extrapolation "
                        f"error, but study {study.name}, step {number} needs {first:g} s "
                        f"to {last:g} s"
                    )
                if isinstance(step, Transient):
                    now = last
        return problems

    def _check_transient_properties(
        self,
        where: str,
        in_step: list[PhysicsSetup],
        reported: set[tuple[Identifier, Identifier, Identifier]],
    ) -> list[Located]:
        """Report properties needed by transient steps that a material lacks.

        Each (physics, region, property) is reported once, at the first
        transient step that needs it. Regions that are unknown or have no
        material were already reported by ``_check_material_properties``.
        """
        problems: list[Located] = []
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
                    label = self._assignment_of(region)
                    problems.append(
                        (
                            f"{where}: physics {setup.label}: material {material.id} in region "
                            f"{region} lacks {spec.name} (needed by transient steps)",
                            ("materials", str(label)) if label else (),
                        )
                    )
        return problems


def _misplaced(where: str, boundary: Identifier, placement: Placement) -> str:
    if placement is Placement.INTERFACE:
        return (
            f"{where}: {boundary} is an outer boundary, but this condition applies only to "
            "interfaces between two regions (geometry.interfaces)"
        )
    return (
        f"{where}: {boundary} is an interface between two regions, but this condition "
        "applies only to outer boundaries"
    )


def _check_property(
    setup: PhysicsSetup, region: Identifier, material: Material, spec: ParameterSpec
) -> list[str]:
    where = f"physics {setup.label}: material {material.id} in region {region}"
    if not material.has_property(spec.name):
        return [f"{where} lacks {spec.name}"] if spec.required else []
    prop: Property = material.get_property(spec.name)
    if isinstance(prop.model, TabulatedModel):
        solved = {v.name: v for v in setup.interface.variables}
        variable = solved.get(prop.model.variable)
        if variable is not None and not prop.model.points[0].has_dimension_of(variable.unit):
            return [
                f"{where}: the table of {spec.name} is in {prop.model.variable}, which has the "
                f"dimension of {variable.unit!r}, but its points are {prop.model.points[0]}"
            ]
    values: tuple[Quantity, ...] = (
        (prop.model.value,) if isinstance(prop.model, ConstantModel) else prop.model.values
    )
    try:
        for value in values:
            spec.check(value)
    except DomainError as error:
        return [f"{where}: {error}"]
    return []


def _check_absolute_tolerance(
    where: str, step: Transient, in_step: Iterable[PhysicsSetup], path: ProblemPath
) -> list[Located]:
    """Report an adaptive absolute tolerance whose unit is not that of every solved field."""
    if step.adaptive is None or step.adaptive.absolute_tolerance is None:
        return []
    value = step.adaptive.absolute_tolerance
    wrong = [
        f"{setup.label}.{variable.name} ({variable.unit})"
        for setup in in_step
        for variable in setup.interface.variables
        if not value.has_dimension_of(variable.unit)
    ]
    if not wrong:
        return []
    return [
        (
            f"{where}: adaptive absolute_tolerance ({value}) must have the unit of the "
            f"fields it bounds: {', '.join(wrong)}",
            (*path, "adaptive", "absolute_tolerance"),
        )
    ]


def _check_initial_values(
    where: str, in_step: list[PhysicsSetup], solved: set[Identifier]
) -> list[str]:
    problems = []
    for setup in in_step:
        if setup.label in solved or setup.interface.quasi_static:
            continue  # starts from the previous step's result, or has no time derivative
        given = {ic.variable for ic in setup.initial_conditions}
        missing = [v.name for v in setup.interface.variables if v.name not in given]
        if missing:
            problems.append(
                f"{where}: physics {setup.label} needs an initial value for "
                f"{_listing(missing)} (or a previous step that solves it)"
            )
    return problems
